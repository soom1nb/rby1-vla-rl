"""ResFiT over frozen pi0.5 targets. All corrections are in port metres."""

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import asdict, dataclass, fields
from itertools import chain
from math import isfinite

import numpy as np
import torch
from torch import Tensor, nn
from torch.nn import functional as F

from .replay import OBS_SHAPES, Episode, check_rotation, finite_array, obs_shapes

LEFT = slice(7, 14)
# Pose-error z-score floors: 1 mm on port XYZ, 0.01 rad on the rotation vector.
# Raw metres (~1e-3) would be invisible next to O(1) image and joint features.
POSE_STD_FLOOR = (0.001,) * 3 + (0.01,) * 3


@dataclass(frozen=True)
class LearnerConfig:
    # Design defaults in docs/07, not calibrated hardware parameters.
    action_scale: tuple[float, float, float] = (0.002, 0.002, 0.003)
    clip_q: float = 0.02
    gamma: float = 0.995
    hidden_dim: int = 1024
    embed_dim: int = 128
    ensemble_size: int = 10
    subset_size: int = 2
    policy_delay: int = 4
    tau: float = 0.005
    actor_lr: float = 5e-6
    critic_lr: float = 1e-4
    # Express all noise scales as fractions of the per-axis action scale.
    target_noise: float = 0.25
    noise_clip: float = 3.0
    exploration_noise: float = 0.25
    warmup_scale: float = 0.5
    # Optional wrist correction about port axes (0=x, 1=y, 2=z), off by
    # default. Limits in radians must be set explicitly (docs/07 §2-1).
    rotation_axes: tuple[int, ...] = ()
    rotation_scale: tuple[float, ...] = ()

    def __post_init__(self):
        sizes = (self.hidden_dim, self.embed_dim, self.ensemble_size, self.subset_size, self.policy_delay)
        if any(type(size) is not int or size < 1 for size in sizes) or self.embed_dim % 4:
            raise ValueError("Expected positive sizes and embed_dim divisible by four")
        if not 0 <= self.gamma <= 1 or not 0 < self.tau <= 1:
            raise ValueError("Expected gamma in [0, 1] and tau in (0, 1]")
        if self.subset_size > self.ensemble_size:
            raise ValueError("Target subset exceeds the critic ensemble")
        if any(not isfinite(x) or x <= 0 for x in (self.actor_lr, self.critic_lr, self.clip_q)):
            raise ValueError("Learning rates and clip_q must be positive and finite")
        if any(
            not isfinite(x) or x < 0 for x in (self.target_noise, self.noise_clip, self.exploration_noise)
        ):
            raise ValueError("Noise parameters must be finite and nonnegative")
        scale = finite_array(self.action_scale, (3,), "action_scale")
        if (scale <= 0).any() or not 0 <= self.warmup_scale <= 1:
            raise ValueError("Expected positive XYZ scales and a warmup fraction in [0, 1]")
        object.__setattr__(self, "action_scale", tuple(map(float, self.action_scale)))
        axes, limits = tuple(self.rotation_axes), tuple(self.rotation_scale)
        if (
            len(axes) > 2
            or len(set(axes)) != len(axes)
            or any(type(a) is not int or a not in (0, 1, 2) for a in axes)
            or len(limits) != len(axes)
            or any(not isfinite(x) or x <= 0 for x in limits)
        ):
            raise ValueError("Rotation residual needs up to two distinct port axes, each with a positive limit")
        object.__setattr__(self, "rotation_axes", axes)
        object.__setattr__(self, "rotation_scale", tuple(map(float, limits)))

    @property
    def width(self) -> int:
        return 3 + len(self.rotation_axes)

    @property
    def scale(self) -> tuple[float, ...]:
        """Per-output limit: XYZ metres, then rotation radians."""
        return self.action_scale + self.rotation_scale

    @property
    def output_names(self) -> list[str]:
        return [*"xyz", *(f"r{'xyz'[a]}" for a in self.rotation_axes)]


@dataclass(frozen=True)
class Statistics:
    """Frozen state and pose z-scores and shared command ranges from successful demos."""

    state_mean: tuple[float, ...] = (0.0,) * 16
    state_std: tuple[float, ...] = (1.0,) * 16
    action_center: tuple[float, ...] = (0.0,) * 16
    action_half_range: tuple[float, ...] = (1.0,) * 16
    pose_mean: tuple[float, ...] = (0.0,) * 6
    pose_std: tuple[float, ...] = (1.0,) * 6

    def __post_init__(self):
        for f in fields(self):
            name = f.name
            arr = finite_array(getattr(self, name), (6,) if name.startswith("pose") else (16,), name)
            if name in ("state_std", "action_half_range", "pose_std") and (arr <= 0).any():
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, tuple(arr.tolist()))

    @classmethod
    def fit(cls, demos: Iterable[Episode]) -> "Statistics":
        # Accumulate only vectors, never camera sequences. Base and commanded
        # angles must share units and scaling in both supervised and RL data.
        states, actions, poses = [], [], []
        setups = set()
        for ep in demos:
            if not ep.reward[-1]:
                raise ValueError("Normalization requires successful demonstrations")
            setups.add((ep.checkpoint_id, ep.calibration_id))
            states.append(ep.state[:-1])
            poses.append(ep.pose_error[:-1])
            actions.extend((ep.action, ep.base[:-1]))
        if len(setups) != 1:
            raise ValueError("Expected demonstrations from a single checkpoint and calibration")
        s = np.concatenate(states).astype(np.float64)
        a = np.concatenate(actions).astype(np.float64)
        p = np.concatenate(poses).astype(np.float64)
        low, high = a.min(0), a.max(0)
        # Range and std floors keep stationary channels (e.g. grippers) finite.
        return cls(
            s.mean(0),
            s.std(0).clip(min=0.1),
            (high + low) / 2,
            ((high - low) / 2).clip(min=0.05),
            p.mean(0),
            np.maximum(p.std(0), POSE_STD_FLOOR),
        )


def _compose(
    base: Tensor, jpinv: Tensor, rotation: Tensor, dx: Tensor, clip_q: float
) -> tuple[Tensor, Tensor]:
    """Shared differentiable execution, actor-loss and target-action path.

    Columns 0:3 of jpinv take the port XYZ rotated into the EE frame. Optional
    rotation columns take port-axis angles as they are.
    """
    dq = (jpinv[..., :3] @ (rotation @ dx[..., :3].unsqueeze(-1))).squeeze(-1)
    if dx.shape[-1] > 3:
        dq = dq + (jpinv[..., 3:] @ dx[..., 3:].unsqueeze(-1)).squeeze(-1)
    left = base[..., LEFT] + dq.clamp(-clip_q, clip_q)
    return torch.cat([base[..., :7], left, base[..., 14:]], dim=-1), dq


def compose_action(base, jpinv, rotation, dx_res, clip_q: float) -> np.ndarray:
    """Apply one bounded left-arm correction, preserving the other nine channels."""
    if not isfinite(clip_q) or clip_q <= 0:
        raise ValueError("Expected a positive finite clip_q")
    rotation = finite_array(rotation, (3, 3), "rotation")
    check_rotation(rotation)
    width = np.shape(dx_res)[-1] if np.ndim(dx_res) == 1 else 0
    values = (
        finite_array(base, (16,), "base"),
        finite_array(jpinv, obs_shapes(width)["jpinv"], "jpinv"),
        rotation,
        finite_array(dx_res, (width,), "dx_res"),
    )
    command, raw = _compose(*(torch.tensor(v) for v in values), clip_q)
    if not (torch.isfinite(command).all() and torch.isfinite(raw).all()):
        raise FloatingPointError("Non-finite joint correction")
    return command.numpy()


def _random_shift(rgb: Tensor, pad: int = 4) -> Tensor:
    """DrQ augmentation with an independent replicated-edge crop per frame."""
    n, _, h, w = rgb.shape
    padded = F.pad(rgb, (pad,) * 4, mode="replicate")
    crops = padded.unfold(2, h, 1).unfold(3, w, 1)
    rows, cols = torch.randint(2 * pad + 1, (2, n), device=rgb.device)
    return crops[torch.arange(n, device=rgb.device), :, rows, cols]


class _Vision(nn.Module):
    """Shallow ViT with the 84 -> 20 -> 9 spatial layout of MinViT."""

    def __init__(self, width: int):
        super().__init__()
        self.patchify = nn.Sequential(
            nn.Conv2d(3, width, 8, stride=4), nn.ReLU(), nn.Conv2d(width, width, 3, stride=2)
        )
        self.position = nn.Parameter(torch.randn(1, 9 * 9, width) * 0.02)
        self.block = nn.TransformerEncoderLayer(
            width,
            nhead=4,
            dim_feedforward=4 * width,
            activation="gelu",
            dropout=0.0,
            batch_first=True,
            norm_first=True,
        )
        self.norm = nn.LayerNorm(width)

    def forward(self, images: Tensor, augment: bool) -> Tensor:
        rgb = images.float() / 255.0 - 0.5
        if augment:
            rgb = _random_shift(rgb)
        tokens = self.patchify(rgb).flatten(2).transpose(1, 2)
        return self.norm(self.block(tokens + self.position)).mean(1)


def _mlp(inputs: int, hidden: int, outputs: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Linear(inputs, hidden),
        nn.LayerNorm(hidden),
        nn.SiLU(),
        nn.Linear(hidden, hidden),
        nn.LayerNorm(hidden),
        nn.SiLU(),
        nn.Linear(hidden, outputs),
    )


class _Critics(nn.Module):
    """Shared trunk, then every head also sees proprio and action directly.

    Same layout as ResFiT's SpatialEmbQEnsemble (heads get cat(trunk, prop,
    action)). Without the skip, a millimetre residual only reaches the heads
    through a LayerNorm bottleneck dominated by image features.
    """

    def __init__(self, inputs: int, cfg: LearnerConfig):
        super().__init__()
        # features[:, skip:] holds state, pose error and base command.
        self.skip = cfg.embed_dim
        self.trunk = nn.Sequential(
            nn.Linear(inputs + 7, cfg.embed_dim), nn.LayerNorm(cfg.embed_dim), nn.SiLU()
        )
        width = cfg.embed_dim + inputs - self.skip + 7
        self.heads = nn.ModuleList(_mlp(width, cfg.hidden_dim, 1) for _ in range(cfg.ensemble_size))

    def forward(self, features: Tensor, left_command: Tensor, indices=None) -> Tensor:
        z = torch.cat([features, left_command], dim=-1)
        h = torch.cat([self.trunk(z), z[:, self.skip :]], dim=-1)
        if indices is None:
            indices = range(len(self.heads))
        return torch.stack([self.heads[i](h).squeeze(-1) for i in indices])


@torch.no_grad()
def _polyak(source: nn.Module, target: nn.Module, tau: float) -> None:
    for src, dst in zip(source.parameters(), target.parameters(), strict=True):
        dst.lerp_(src, tau)


class Learner:
    """One update equals one critic step. The caller controls UTD and replay."""

    def __init__(
        self, config: LearnerConfig, device: str = "cpu", stats: Statistics | None = None, *, inference_only=False
    ):
        self.config = config
        self.device = torch.device(device)
        self.updates = self.warmup_updates = 0
        self.inference_only = inference_only
        self._set_stats(stats if stats is not None else Statistics())
        self._scale = torch.tensor(config.scale, dtype=torch.float32, device=self.device)
        # Wrist embedding + standardized state + standardized pose error
        # + the frozen policy's current absolute command, normalized.
        inputs = config.embed_dim + 16 + 6 + 16
        self.encoder = _Vision(config.embed_dim).to(self.device)
        self.actor = _mlp(inputs, config.hidden_dim, config.width).to(self.device)
        nn.init.zeros_(self.actor[-1].weight)
        nn.init.zeros_(self.actor[-1].bias)
        if inference_only:
            self.actor.eval()
            self.encoder.eval()
            return
        self.critics = _Critics(inputs, config).to(self.device)
        self.target_actor = deepcopy(self.actor).requires_grad_(False).eval()
        self.target_critics = deepcopy(self.critics).requires_grad_(False).eval()
        self.target_encoder = deepcopy(self.encoder).requires_grad_(False).eval()
        self.actor_opt = torch.optim.Adam(self.actor.parameters(), lr=config.actor_lr)
        self.critic_opt = torch.optim.Adam(
            chain(self.critics.parameters(), self.encoder.parameters()), lr=config.critic_lr
        )

    def _set_stats(self, stats: Statistics) -> None:
        self.stats = stats
        self._norm = {
            k: torch.tensor(v, dtype=torch.float32, device=self.device) for k, v in asdict(stats).items()
        }

    def _normalize_action(self, command: Tensor) -> Tensor:
        # Not clamped to the demo range: outside it the critic would alias commands and the actor
        # gradient would vanish. Joint commands stay bounded by clip_q and the joint limits (ADR-046).
        return (command - self._norm["action_center"]) / self._norm["action_half_range"]

    def _tensor(self, data, shape: tuple, name: str) -> Tensor:
        values = finite_array(data, shape, name)
        return torch.as_tensor(np.require(values, requirements=["C", "W"]), device=self.device)

    def _features(
        self,
        state: Tensor,
        base: Tensor,
        pose: Tensor,
        images: np.ndarray,
        *,
        target: bool = False,
        augment: bool = False,
    ) -> Tensor:
        shape = (len(state), *OBS_SHAPES["images"])
        if images.shape != shape or images.dtype != np.uint8:
            raise ValueError(f"Expected uint8 left wrist RGB {shape}")
        pixels = torch.as_tensor(np.require(images, requirements=["C", "W"]), device=self.device)
        encoder = self.target_encoder if target else self.encoder
        normalized = (state - self._norm["state_mean"]) / self._norm["state_std"]
        pose = (pose - self._norm["pose_mean"]) / self._norm["pose_std"]
        return torch.cat([encoder(pixels, augment), normalized, pose, self._normalize_action(base)], dim=1)

    @torch.inference_mode()
    def act(self, state, base, images, pose_error, jpinv, rotation, *, mode="eval", rng=None):
        """Alg1 L1-3, L8: return (proposed 16D command, XYZ metres [+ rotation rad]). The caller gates insertion.

        Store the post-safety command in Episode.action. No command is sent here.
        """
        if mode not in ("eval", "warmup", "explore"):
            raise ValueError("mode must be eval, warmup or explore")
        if mode != "eval" and rng is None:
            raise ValueError("Stochastic modes require an explicit numpy Generator")
        cfg = self.config
        obs = self._tensor(state, (16,), "state")[None]
        nominal = self._tensor(base, (16,), "base")[None]
        pose = self._tensor(pose_error, (6,), "pose_error")[None]
        image = np.asarray(images)
        if image.shape != OBS_SHAPES["images"] or image.dtype != np.uint8:
            raise ValueError("Expected left wrist RGB uint8 [3, 84, 84]")
        if mode == "warmup":
            unit = rng.uniform(-cfg.warmup_scale, cfg.warmup_scale, size=cfg.width)
        else:
            x = self._features(obs, nominal, pose, image[None])
            unit = self.actor(x).tanh()[0].cpu().numpy()
            if mode == "explore":
                unit = unit + rng.normal(0, cfg.exploration_noise, size=cfg.width)
        dx = np.clip(unit, -1.0, 1.0).astype(np.float32) * np.asarray(cfg.scale, np.float32)
        return compose_action(base, jpinv, rotation, dx, cfg.clip_q), dx

    def _policy_action(self, x: Tensor, base: Tensor, jpinv: Tensor, rotation: Tensor, *, target=False):
        policy = self.target_actor if target else self.actor
        unit = policy(x).tanh()
        if target and self.config.target_noise:
            noise = torch.randn_like(unit) * self.config.target_noise
            limit = self.config.noise_clip
            unit = (unit + noise.clamp(-limit, limit)).clamp(-1.0, 1.0)
        dx = unit * self._scale
        command, raw_dq = _compose(base, jpinv, rotation, dx, self.config.clip_q)
        return self._normalize_action(command)[:, LEFT], dx, raw_dq

    def _inputs(self, batch: dict, n: int, prefix: str = "") -> tuple[Tensor, ...]:
        arrays = {}
        for name, shape in obs_shapes(self.config.width).items():
            if name != "images":
                key = prefix + name
                arrays[name] = self._tensor(batch[key], (n, *shape), key)
        x = self._features(
            arrays["state"],
            arrays["base"],
            arrays["pose_error"],
            batch[prefix + "images"],
            target=bool(prefix),
            augment=True,
        )
        return x, arrays["base"], arrays["jpinv"], arrays["rotation"]

    @torch.no_grad()
    def _target(self, batch: dict, reward: Tensor, discount: Tensor) -> Tensor:
        """Alg1 L13-15: n-step target with the smoothed target action and a random critic subset min."""
        inputs = self._inputs(batch, len(reward), "next_")
        left, _, _ = self._policy_action(*inputs, target=True)
        subset = torch.randperm(self.config.ensemble_size)[: self.config.subset_size].tolist()
        q = self.target_critics(inputs[0], left, subset)
        return reward + discount * q.amin(dim=0)

    def update(self, batch: dict[str, np.ndarray], critic_only: bool = False) -> dict[str, float]:
        """Alg1 L13-21: all heads regress actual left commands. Only the critic trains the encoder.

        Critic step and Polyak every call (L13-18), actor and its Polyak every policy_delay calls (L19-21).
        """
        if self.inference_only:
            raise RuntimeError("An actor snapshot cannot be trained")
        n = len(batch["state"])
        if not n:
            raise ValueError("Empty batch")
        action = self._tensor(batch["action"], (n, 16), "action")
        reward = self._tensor(batch["reward"], (n,), "reward")
        discount = self._tensor(batch["discount"], (n,), "discount")
        if torch.any((discount < 0) | (discount > 1)):
            raise ValueError("Bootstrap discount must lie in [0, 1]")
        y = self._target(batch, reward, discount)
        x, base, jpinv, rotation = self._inputs(batch, n)
        values = self.critics(x, self._normalize_action(action)[:, LEFT])
        loss = F.mse_loss(values, y.expand_as(values))
        self.critic_opt.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(
            chain(self.critics.parameters(), self.encoder.parameters()), 1.0, error_if_nonfinite=True
        )
        self.critic_opt.step()
        _polyak(self.critics, self.target_critics, self.config.tau)
        _polyak(self.encoder, self.target_encoder, self.config.tau)
        self.updates += 1
        metrics = {
            "critic_loss": loss.item(),
            "q_mean": values.detach().mean().item(),
            "q_std": values.detach().std(0, unbiased=False).mean().item(),
            "target_mean": y.mean().item(),
        }
        if critic_only:
            self.warmup_updates += 1
        elif (self.updates - self.warmup_updates) % self.config.policy_delay == 0:
            # The actor maximizes the ensemble mean through J+, rotation and
            # both clipping stages. Freeze the encoder and critic gradients.
            x = x.detach()
            left, dx, raw_dq = self._policy_action(x, base, jpinv, rotation)
            actor_loss = -self.critics(x, left).mean()
            self.actor_opt.zero_grad(set_to_none=True)
            actor_loss.backward(inputs=tuple(self.actor.parameters()))
            nn.utils.clip_grad_norm_(self.actor.parameters(), 1.0, error_if_nonfinite=True)
            self.actor_opt.step()
            _polyak(self.actor, self.target_actor, self.config.tau)
            dx = dx.detach().abs()
            raw_dq = raw_dq.detach().abs()
            metrics.update(
                actor_loss=actor_loss.item(),
                saturation=((dx / self._scale) > 0.95).float().mean().item(),
                clip_q_count=float((raw_dq > self.config.clip_q).sum().item()),
            )
            names = self.config.output_names
            for axis, mean, maximum in zip(names, dx.mean(0).tolist(), dx.amax(0).tolist(), strict=True):
                metrics[f"dx_{axis}_mean"] = mean
                metrics[f"dx_{axis}_max"] = maximum
            for i, value in enumerate(raw_dq.amax(0).tolist()):
                metrics[f"dq_{i}_max"] = value
        return metrics

    _checkpoint_keys = (
        "actor",
        "critics",
        "encoder",
        "target_actor",
        "target_critics",
        "target_encoder",
        "actor_opt",
        "critic_opt",
    )

    def state_dict(self) -> dict:
        return {
            "config": asdict(self.config),
            "stats": asdict(self.stats),
            "updates": self.updates,
            "warmup_updates": self.warmup_updates,
            **{key: getattr(self, key).state_dict() for key in self._checkpoint_keys},
        }

    def load_state_dict(self, data: dict) -> None:
        if data["config"] != asdict(self.config):
            raise ValueError("Learner config differs from checkpoint")
        if set(data["stats"]) != {f.name for f in fields(Statistics)}:
            # Never fall back to identity pose scaling for an older checkpoint.
            raise ValueError("Checkpoint normalization format differs. Retrain from the demos")
        self._set_stats(Statistics(**data["stats"]))
        for key in self._checkpoint_keys:
            getattr(self, key).load_state_dict(data[key])
        self.updates = int(data["updates"])
        self.warmup_updates = int(data["warmup_updates"])

    @classmethod
    def from_state_dict(cls, data: dict, device: str = "cpu") -> "Learner":
        if data.get("actor_only"):
            return cls.from_actor_state(data, device)
        learner = cls(LearnerConfig(**data["config"]), device)
        learner.load_state_dict(data)
        return learner

    def actor_state_dict(self) -> dict:
        """What the executor needs to act: about 7 MB instead of the full learner."""
        return {
            "actor_only": True,
            "config": asdict(self.config),
            "stats": asdict(self.stats),
            "updates": self.updates,
            "warmup_updates": self.warmup_updates,
            "actor": self.actor.state_dict(),
            "encoder": self.encoder.state_dict(),
        }

    @classmethod
    def from_actor_state(cls, data: dict, device: str = "cpu") -> "Learner":
        if set(data["stats"]) != {f.name for f in fields(Statistics)}:
            raise ValueError("Checkpoint normalization format differs. Retrain from the demos")
        learner = cls(LearnerConfig(**data["config"]), device, Statistics(**data["stats"]), inference_only=True)
        learner.actor.load_state_dict(data["actor"])
        learner.encoder.load_state_dict(data["encoder"])
        learner.updates, learner.warmup_updates = int(data["updates"]), int(data["warmup_updates"])
        return learner
