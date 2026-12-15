"""Insertion-only transitions. All observations belong to the same attempt."""

from collections import deque
from dataclasses import dataclass, fields, replace
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

# Per-frame quantities are saved once. At step t, rotation maps port XYZ to
# the EE frame, and jpinv maps EE translation to left-arm joint offsets. With
# the optional rotation residual jpinv gains one column per port axis (7x4 or
# 7x5) and dx_res the matching angles. Every episode of a replay has one width.
RESIDUAL_WIDTHS = (3, 4, 5)
OBS_SHAPES = {
    "state": (16,),
    "base": (16,),
    "pose_error": (6,),
    "jpinv": (7, 3),
    "rotation": (3, 3),
    "images": (3, 84, 84),
}


def finite_array(value, shape: tuple[int, ...], name: str) -> np.ndarray:
    arr = np.asarray(value)
    if arr.shape != shape or arr.dtype.kind not in "iuf":
        raise ValueError(f"{name} must be a real array of shape {shape}")
    with np.errstate(over="ignore"):
        arr = arr.astype(np.float32, copy=False)
    if not np.isfinite(arr).all():
        raise ValueError(f"Non-finite values in {name}")
    return arr


def check_rotation(rotation: np.ndarray) -> None:
    if not (
        np.allclose(rotation.swapaxes(-1, -2) @ rotation, np.eye(3), atol=1e-4)
        and np.allclose(np.linalg.det(rotation), 1.0, atol=1e-4)
    ):
        raise ValueError("Expected proper port-to-EE rotation matrices")


def obs_shapes(width: int = 3) -> dict[str, tuple[int, ...]]:
    if width not in RESIDUAL_WIDTHS:
        raise ValueError("Residual width must be 3 (XYZ) plus at most two rotation axes")
    return {**OBS_SHAPES, "jpinv": (7, width)}


def _positive_int(value: int) -> bool:
    return isinstance(value, (int, np.integer)) and not isinstance(value, bool) and value > 0


@dataclass(frozen=True, slots=True, eq=False)
class Episode:
    """A complete attempt between alignment and terminal feedback.

    T commands require T+1 observations, including the pre-reset frame.
    action is the actual command after any limits, or the human demonstration.
    images is the left wrist only. dx_res records port metres before joint
    clipping and is absent for human demos. All frames here are insertion
    frames. A timeout sets truncated, but still has no continuation value.
    """

    state: np.ndarray
    base: np.ndarray
    action: np.ndarray
    reward: np.ndarray
    terminated: bool
    truncated: bool
    images: np.ndarray
    pose_error: np.ndarray
    jpinv: np.ndarray
    rotation: np.ndarray
    checkpoint_id: str
    episode_id: str
    weights_version: int = 0
    dx_res: np.ndarray | None = None
    chunk_idx: np.ndarray | None = None
    failure_code: str = ""
    calibration_id: str = ""
    source: str = "mock"

    @property
    def width(self) -> int:
        return int(np.shape(self.jpinv)[-1])

    def __post_init__(self):
        for key in ("terminated", "truncated"):
            arr = np.asarray(getattr(self, key))
            if arr.shape != () or arr.dtype != np.bool_:
                raise ValueError(f"{key} must be a scalar boolean")
            object.__setattr__(self, key, bool(arr))
        if self.terminated == self.truncated:
            raise ValueError("Exactly one of terminated and truncated must be true")

        for key in ("checkpoint_id", "episode_id", "calibration_id", "failure_code", "source"):
            arr = np.asarray(getattr(self, key))
            if arr.shape != () or arr.dtype.kind != "U":
                raise ValueError(f"{key} must be a string")
            object.__setattr__(self, key, arr.item())
        if not self.episode_id.strip() or not self.checkpoint_id.strip():
            raise ValueError("Both episode_id and checkpoint_id must be supplied")
        if self.source not in ("demo", "online", "mock", "evaluation"):
            raise ValueError("Unknown episode provenance")
        version = np.asarray(self.weights_version)
        if version.shape != () or version.dtype.kind not in "iu" or int(version) < 0:
            raise ValueError("An episode uses a single nonnegative weights_version")
        object.__setattr__(self, "weights_version", int(version))

        action = np.asarray(self.action)
        if action.ndim != 2 or not len(action):
            raise ValueError("Expected at least one command")
        t = len(action)
        reward = np.asarray(self.reward)
        if (
            reward.shape != (t,)
            or reward.dtype.kind not in "iuf"
            or reward[:-1].any()
            or reward[-1] not in (0, 1)
        ):
            raise ValueError("Only the final transition can earn binary success reward")
        if self.source == "demo" and (self.dx_res is not None or not np.asarray(self.reward)[-1]):
            raise ValueError("Demonstrations must contain human actions and success")
        if self.source == "online" and self.dx_res is None:
            raise ValueError("Online attempts must log the proposed XYZ residual")
        if reward[-1] and (self.truncated or self.failure_code):
            raise ValueError("A timeout or failure cannot be successful")
        if self.failure_code:
            codes = {"F2", "F3", "F4", "F5", "F6", "F7", "F8"}
            if self.source in ("evaluation", "mock"):
                codes.update(("F0", "F1"))  # full-task runs fail before alignment too
            if self.failure_code not in codes:
                raise ValueError("Invalid failure code for this episode source")
            if (self.failure_code == "F7") != self.truncated:
                raise ValueError("F7 must correspond to a timeout")

        def store(key: str, value: np.ndarray):
            snapshot = value.copy()
            snapshot.setflags(write=False)
            object.__setattr__(self, key, snapshot)

        width = np.shape(self.jpinv)[-1] if np.ndim(self.jpinv) == 3 else 0
        shapes = {k: (t + 1, *s) for k, s in obs_shapes(width).items() if k != "images"}
        shapes.update(action=(t, 16), reward=(t,))
        if self.dx_res is not None:
            shapes["dx_res"] = (t, width)
        for key, shape in shapes.items():
            store(key, finite_array(getattr(self, key), shape, key))
        check_rotation(self.rotation)
        images = np.asarray(self.images)
        if images.dtype != np.uint8 or images.shape != (t + 1, *OBS_SHAPES["images"]):
            raise ValueError("Expected left wrist RGB uint8 [T+1, 3, 84, 84]")
        store("images", images)
        if self.chunk_idx is not None:
            chunks = np.asarray(self.chunk_idx)
            if chunks.shape != (t,) or chunks.dtype.kind not in "iu" or (chunks < 0).any():
                raise ValueError("Expected one nonnegative chunk index per transition")
            store("chunk_idx", chunks)

    def __len__(self):
        return len(self.action)

    def save(self, path: str | Path) -> None:
        """Publish a complete NPZ atomically. Existing data is never replaced."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        arrays = {f.name: getattr(self, f.name) for f in fields(self) if getattr(self, f.name) is not None}
        with NamedTemporaryFile(dir=path.parent) as tmp:
            np.savez_compressed(tmp, **arrays)
            tmp.flush()
            path.hardlink_to(tmp.name)

    @classmethod
    def load(cls, path: str | Path) -> "Episode":
        archive = np.load(path, allow_pickle=False)
        if not isinstance(archive, np.lib.npyio.NpzFile):
            raise ValueError(f"Expected an NPZ episode at {path}")  # noqa: TRY004
        with archive as data:
            names = {f.name for f in fields(cls)}
            keys = set(data.files)
            if keys - names or names - keys - {"dx_res", "chunk_idx"} or len(keys) != len(data.files):
                raise ValueError(f"Unexpected episode fields in {path}")
            return cls(**data)


class Replay:
    """FIFO eviction and uniform transition sampling within a single setup."""

    def __init__(self, capacity: int, n_step: int = 3, gamma: float = 0.995):
        if not _positive_int(capacity) or not _positive_int(n_step) or not 0 <= gamma <= 1:
            raise ValueError("Expected positive capacity and n_step, gamma in [0, 1]")
        self.capacity = int(capacity)
        self.n_step = int(n_step)
        self.gamma = float(gamma)
        self._episodes: deque[Episode] = deque()
        self._index = None
        self._size = 0
        self.setup: tuple[str, str] | None = None
        self.width: int | None = None

    def __len__(self):
        return self._size

    def add(self, episode: Episode) -> None:
        setup = (episode.checkpoint_id, episode.calibration_id)
        if self.setup is not None and setup != self.setup:
            raise ValueError("Rebuild replay after a checkpoint or calibration change")
        if self.width is not None and episode.width != self.width:
            raise ValueError("All episodes of a replay need the same residual width")
        self.setup, self.width = setup, episode.width
        self._index = None
        self._episodes.append(episode)
        self._size += len(episode)
        while self._size > self.capacity:
            oldest = self._episodes.popleft()
            excess = self._size - self.capacity
            if excess < len(oldest):
                # Also handles an episode longer than the whole buffer.
                suffix = {
                    f.name: a[excess:]
                    for f in fields(oldest)
                    if isinstance(a := getattr(oldest, f.name), np.ndarray)
                }
                self._episodes.appendleft(replace(oldest, **suffix))
            self._size -= min(len(oldest), excess)

    def sample(self, count: int, rng: np.random.Generator) -> dict[str, np.ndarray]:
        if not self or not _positive_int(count):
            raise ValueError("Sampling requires nonempty replay and a positive count")
        if self._index is None:
            self._index = tuple(self._episodes), np.cumsum([0, *map(len, self._episodes)])
        episodes, offsets = self._index
        indices = rng.integers(self._size, size=count)
        episode_ids = np.searchsorted(offsets, indices, side="right") - 1
        starts = indices - offsets[episode_ids]

        batch = {}
        shapes = obs_shapes(self.width)
        for key, shape in shapes.items():
            dtype = np.uint8 if key == "images" else np.float32
            batch[key] = np.empty((count, *shape), dtype)
            batch["next_" + key] = np.empty_like(batch[key])
        batch["action"] = np.empty((count, 16), np.float32)
        for key in ("reward", "discount"):
            batch[key] = np.empty(count, np.float32)
        for row, (ep_id, start) in enumerate(zip(episode_ids, starts, strict=True)):
            ep = episodes[ep_id]
            end = min(start + self.n_step, len(ep))
            steps = end - start
            # Retrieve *all* target inputs at t + steps, including J+ and R.
            for key in shapes:
                frames = getattr(ep, key)
                batch[key][row] = frames[start]
                batch["next_" + key][row] = frames[end]
            batch["action"][row] = ep.action[start]
            # Reward is sparse and binary, so at most one term is nonzero.
            batch["reward"][row] = self.gamma ** (steps - 1) * ep.reward[end - 1]
            batch["discount"][row] = 0.0 if end == len(ep) else self.gamma**steps
        return batch


def mixed_batch(
    offline: Replay, online: Replay, batch_size: int, rng: np.random.Generator
) -> dict[str, np.ndarray]:
    """Alg1 L11-12: draw equal counts from both pools."""
    if not _positive_int(batch_size) or batch_size % 2:
        raise ValueError("Symmetric sampling requires a positive even batch size")
    if not offline or not online:
        raise ValueError("Both demonstration and online replay must contain transitions")
    if (offline.gamma, offline.n_step, offline.setup, offline.width) != (
        online.gamma,
        online.n_step,
        online.setup,
        online.width,
    ):
        raise ValueError("Both pools must share gamma, horizon, frozen policy, calibration and width")
    demos = offline.sample(batch_size // 2, rng)
    trials = online.sample(batch_size // 2, rng)
    return {key: np.concatenate((demos[key], trials[key])) for key in demos}
