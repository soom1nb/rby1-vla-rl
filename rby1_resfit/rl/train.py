"""Episode-wise ResFiT trainer. Rebuild replay from immutable inputs on resume."""

import argparse
import hashlib
import json
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import torch
import yaml

from ..executor.pi05_client import PREFIX
from .learner import Learner, LearnerConfig, Statistics
from .replay import Episode, Replay, mixed_batch

CONFIG = Path(__file__).resolve().parents[1] / "configs/rl.yaml"


@dataclass(frozen=True)
class Schedule:
    batch_size: int = 256
    n_step: int = 3
    capacity: int = 200000
    utd: int = 4
    learning_starts: int = 3000
    critic_warmup: int = 5000

    def __post_init__(self):
        if any(type(v) is not int or v < 0 for v in asdict(self).values()):
            raise ValueError("Expected nonnegative integer parameters")
        if (
            not min(self.batch_size, self.n_step, self.capacity, self.utd)
            or self.batch_size % 2
            or self.learning_starts > self.capacity
        ):
            raise ValueError("Need even positive batch, valid capacity, horizon and UTD")


class Trainer:
    def __init__(self, demos, config, schedule, *, seed=0, device="cpu", synthetic=False):
        self.schedule = schedule
        self.synthetic = synthetic
        self.rng = np.random.default_rng(seed)
        torch.manual_seed(seed)
        self.demos = Replay(schedule.capacity, schedule.n_step, config.gamma)
        self.online = Replay(schedule.capacity, schedule.n_step, config.gamma)
        self.ids = set()
        self.steps = 0
        self.history = []
        self.task = None
        self.alignment_rule = None
        demos = list(demos)
        if not demos or sum(map(len, demos)) > schedule.capacity:
            raise ValueError("Need a nonempty demo set that fits the replay capacity")
        for ep in demos:
            if (
                ep.source != ("mock" if synthetic else "demo")
                or not ep.calibration_id
                or ep.episode_id in self.ids
                or not ep.reward[-1]
                or ep.chunk_idx is None
                or not np.array_equal(ep.chunk_idx, np.arange(len(ep)) // PREFIX)
            ):
                raise ValueError("Invalid demonstration or provenance")
            if ep.width != config.width:
                raise ValueError("Demo residual width differs from the learner config")
            self.ids.add(ep.episode_id)
            self.demos.add(ep)
        self.learner = Learner(config, device=device, stats=Statistics.fit(demos))

    @property
    def mode(self):
        return "warmup" if self.steps < self.schedule.learning_starts else "explore"

    def add(self, ep, *, replay_only=False):
        """Alg1 L10-12: store one finished attempt, then run critic warmup and UTD updates on new steps."""
        if (
            ep.source != ("mock" if self.synthetic else "online")
            or ep.episode_id in self.ids
            or not ep.calibration_id
            or (ep.checkpoint_id, ep.calibration_id) != self.demos.setup
            or ep.dx_res is None
            or ep.width != self.learner.config.width
            or (not ep.reward[-1] and not ep.failure_code)
            or ep.chunk_idx is None
            or not np.array_equal(ep.chunk_idx, np.arange(len(ep)) // PREFIX)
        ):
            raise ValueError("Unusable, duplicate or incompatible online attempt")
        self.ids.add(ep.episode_id)
        self.online.add(ep)
        before = self.steps
        self.steps += len(ep)
        if replay_only or self.steps < self.schedule.learning_starts:
            return {}
        cfg = self.schedule
        warmup = max(0, cfg.critic_warmup - self.learner.warmup_updates)
        updates = cfg.utd * (self.steps - max(before, cfg.learning_starts))
        totals, counts = {}, {}
        for step in range(warmup + updates):
            batch = mixed_batch(self.demos, self.online, cfg.batch_size, self.rng)
            for key, value in self.learner.update(batch, critic_only=step < warmup).items():
                if not np.isfinite(value):
                    raise FloatingPointError(key)
                totals[key] = totals.get(key, 0.0) + value
                counts[key] = counts.get(key, 0) + 1
        return {k: v / counts[k] for k, v in totals.items()}

    def save(self, path, demo_hash):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=CONFIG.parent, capture_output=True, text=True, check=False
        ).stdout.strip()
        # No live objects or pickle-only Python classes in the checkpoint.
        data = {
            "learner": self.learner.state_dict(),
            "schedule": asdict(self.schedule),
            "setup": self.demos.setup,
            "steps": self.steps,
            "history": self.history,
            "synthetic": self.synthetic,
            "demo_hash": demo_hash,
            "git": revision,
            "task": self.task,
            "alignment_rule": self.alignment_rule,
            "rng": json.dumps(self.rng.bit_generator.state),
            "torch_rng": torch.random.get_rng_state(),
            "cuda_rng": torch.cuda.get_rng_state_all() if self.learner.device.type == "cuda" else [],
        }
        with NamedTemporaryFile(dir=path.parent) as tmp:
            torch.save(data, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            path.hardlink_to(tmp.name)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(demos, online, *, resume=None, config=CONFIG, seed=0, device="cpu", synthetic=False):
    """Trainer from immutable demos and an optional checkpoint. Returns (trainer, demo_hash, history)."""
    settings = yaml.safe_load(config.read_text())
    cfg, schedule = LearnerConfig(**settings["learner"]), Schedule(**settings["training"])
    manifest = demos / "manifest.json"
    data = json.loads(manifest.read_text())
    items = data["episodes"]
    paths = sorted(demos.glob("demo_*.npz"))
    if data["prefix"] != PREFIX or [p.stem for p in paths] != [e["id"] for e in items]:
        raise ValueError("Incomplete or mismatched demo set")
    if tuple(data.get("rotation_axes", ())) != cfg.rotation_axes:
        raise ValueError("Demo J+ was computed for different rotation axes. Rerun precompute")
    demo_hash = [digest(p) for p in [manifest, *paths]]

    def approved():
        for p, entry in zip(paths, items, strict=True):
            ep = Episode.load(p)
            if ep.episode_id != p.stem or entry["transitions"] != len(ep):
                raise ValueError(f"Demo length or ID mismatch: {p}")
            yield ep

    trainer = Trainer(approved(), cfg, schedule, seed=seed, device=device, synthetic=synthetic)
    trainer.task = data["task"]
    trainer.alignment_rule = data.get("alignment_rule")
    if trainer.demos.setup != (data["checkpoint_id"], data["calibration_id"]):
        raise ValueError("Different calibration or π0.5 checkpoint")
    if not online.is_dir():
        raise NotADirectoryError(online)
    previous = []
    if resume:
        ckpt = torch.load(resume, weights_only=True, map_location="cpu")
        if (
            ckpt["synthetic"] != synthetic
            or ckpt.get("alignment_rule") != trainer.alignment_rule
            or ckpt["task"] != trainer.task
            or ckpt["demo_hash"] != demo_hash
            or ckpt["schedule"] != asdict(schedule)
            or ckpt["setup"] != trainer.demos.setup
        ):
            raise ValueError("Cannot resume with different inputs or training settings")
        trainer.learner.load_state_dict(ckpt["learner"])
        trainer.rng.bit_generator.state = json.loads(ckpt["rng"])
        torch.random.set_rng_state(ckpt["torch_rng"])
        if device.startswith("cuda") and ckpt["cuda_rng"]:
            torch.cuda.set_rng_state_all(ckpt["cuda_rng"])
        previous = ckpt["history"]
    return trainer, demo_hash, previous


def ingest(trainer, path, index, previous, *, numbered=False):
    """Alg1 L10: add online file `index`. Files already in the checkpoint history only refill replay."""
    record = (path.name, digest(path))
    restore = index < len(previous)
    if restore and previous[index] != record:
        raise ValueError(f"Episode order or content changed at {path.name}")
    ep = Episode.load(path)
    if numbered and (ep.episode_id != path.stem or path.name != f"{index + 1:06d}.npz"):
        raise ValueError("Wrong online episode number")
    metrics = trainer.add(ep, replay_only=restore)
    trainer.history.append(record)
    return ep, metrics, restore


def train(demos, online, output, *, resume=None, config=CONFIG, seed=0, device="cpu"):
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    if partial := sorted(output.parent.glob(f"{output.stem}.ep*.pt")):
        raise FileExistsError(f"{partial[0]}: choose a new --output")  # checked before hours of training
    trainer, demo_hash, previous = prepare(demos, online, resume=resume, config=config, seed=seed, device=device)
    files = sorted(online.glob("*.npz"))
    if len(files) < len(previous):
        raise ValueError("Online episodes needed to resume are missing")
    for i, p in enumerate(files):
        ep, metrics, restore = ingest(trainer, p, i, previous)
        if not restore:
            if (i + 1) % 10 == 0 and i + 1 < len(files):
                trainer.save(output.with_name(f"{output.stem}.ep{i + 1:06d}.pt"), demo_hash)
            print(
                json.dumps(
                    dict(
                        episode=ep.episode_id, steps=trainer.steps, updates=trainer.learner.updates, **metrics
                    )
                ),
                flush=True,
            )
    trainer.save(output, demo_hash)
    return trainer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("demos", "online", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--config", type=Path, default=CONFIG)
    trainer = train(**vars(parser.parse_args()))
    if not trainer.learner.updates:
        print("Initialization only. No RL updates yet.")
    print(f"Saved version {trainer.learner.updates}, next collection mode {trainer.mode}")


if __name__ == "__main__":
    main()
