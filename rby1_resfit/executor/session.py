"""Attach one frozen actor snapshot to a separately supplied environment."""

from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

from .episode_runner import collect
from .pi05_client import ChunkPolicy


class _BaseOnly:
    """Stand-in learner for base_only before any RL checkpoint exists. Never acts."""

    updates = 0

    def __init__(self):
        from ..rl.learner import LearnerConfig

        self.config = LearnerConfig()

    def act(self, *args, **kwargs):
        raise RuntimeError("Base-only mode cannot request a residual")


def load_policy(checkpoint, device="cpu"):
    """Full learner checkpoint or actor snapshot -> (learner, checkpoint dict)."""
    from ..rl.learner import Learner

    data = torch.load(checkpoint, map_location="cpu", weights_only=True)
    return Learner.from_state_dict(data["learner"], device=device), data


def run_attempt(
    env,
    model,
    port,
    limits,
    infer,
    prompt,
    *,
    checkpoint,
    output,
    seed,
    mode="train",
    real=False,
    device="cpu",
    max_steps=450,
    rule=None,
    episode_id=None,
    **options,
):
    """Load only at an episode boundary. Save one atomic NPZ unless marked invalid.

    Supply a new file name for each attempt, or output=None to let the caller
    confirm the label and save. base_only may run without a checkpoint (π0.5
    evaluation before any RL). Held-out evaluation files are not accepted by
    the trainer. Production device setup and resets belong to env.
    `options` go to collect (full_task, start_check, video, zero_required, notes).
    """
    if output is not None:
        output = Path(output)
        if output.suffix != ".npz" or output.exists() or output.is_symlink():
            raise ValueError("Expected a new .npz path")
    if mode not in ("train", "base_only", "eval"):
        raise ValueError("Unknown session mode")
    if checkpoint is None:
        if mode != "base_only":
            raise ValueError("Only base_only runs without a learner checkpoint")
        agent, ckpt_id = _BaseOnly(), getattr(infer, "checkpoint_id", "")
        if not ckpt_id:
            raise ValueError("base_only needs a checkpoint-bound π0.5 client")
    else:
        agent, data = load_policy(checkpoint, device)
        ckpt_id, calibration_id = data["setup"]
        if calibration_id != port.id or env.is_mock is not data["synthetic"]:
            raise ValueError("Calibration or mock flag differs from checkpoint")
        if not data["synthetic"] and data["task"] != prompt:
            raise ValueError("Task prompt differs from the demonstration prompt")
        if rule is not None and data.get("alignment_rule") != asdict(rule):
            raise ValueError("Alignment rule differs from the checkpoint's demonstrations")  # M2-02: snapshots too
        if mode == "train":
            mode = "warmup" if data["steps"] < data["schedule"]["learning_starts"] else "explore"
    if real and (env.is_mock or infer.checkpoint_id != ckpt_id):
        raise ValueError("Frozen π0.5 checkpoint mismatch")
    policy = ChunkPolicy(infer, prompt)
    ep = collect(
        env,
        policy,
        agent,
        model,
        port,
        limits,
        episode_id=episode_id or (output.stem if output is not None else f"attempt_{seed}"),
        checkpoint_id=ckpt_id,
        max_steps=max_steps,
        mode=mode,
        rule=rule,
        real=real,
        rng=np.random.default_rng(seed),
        **options,
    )
    if ep is not None and output is not None:
        ep.save(output)
    return ep


class FullTaskPreview:
    """Sequential offline proposals for pickup, handover, approach and insertion.

    No commands are sent. Stop at the first terminal indication or latched gate
    failure. The caller starts a new preview for each new demonstration.
    """

    def __init__(self, model, port, policy, actor, rule=None):
        from .stage_detector import Rule, StageDetector

        self.model, self.port, self.policy, self.actor = model, port, policy, actor
        self.gate = StageDetector(rule or Rule(), require_regrasp=True)
        self.done = False
        self.policy.reset()

    def propose(self, obs, *, terminal=False):
        from .episode_runner import _validate
        from .pi05_client import wrist

        if self.done or terminal:
            self.done = True
            return None
        _validate(obs, self.model)
        was_on = self.gate.active
        pose = self.port.error(self.model.fk(obs.q))
        active = self.gate.update(obs.state, pose[:3])
        if self.gate.failure:
            self.done = True
            return None
        if active and not was_on:
            self.policy.reset()
        base = self.policy.action(obs.state, obs.images)
        if not active or self.actor is None:
            width = 3 if self.actor is None else len(self.actor.config.scale)
            return base, base.copy(), np.zeros(width, np.float32)
        features = self.model.features(obs.q, base, self.port, self.actor.config.rotation_axes)
        command, dx = self.actor.act(obs.state, base, wrist(obs.images), *features, mode="eval")
        return base, command, dx
