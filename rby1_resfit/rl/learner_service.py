"""[옆PC] Continuous ResFiT learner: watch online/, update, publish actor snapshots.

    python -m rby1_resfit.rl.learner_service --run ~/rb_runs/<run> --demos <demos> --device cuda

Layout under --run (the UPC executor pushes online/ and eval_scores.json):
    online/NNNNNN.npz     completed attempts, written atomically by rsync
    ckpt/epNNNNNN.pt      full learner state after N online episodes
    actor/epNNNNNN.pt     actor + encoder snapshot for the executor
    actor/latest.json     newest snapshot, replaced atomically
    learner_log.jsonl     per episode: arrival, learner seconds, updates, metrics

The executor waits when more than one episode behind. It starts each attempt with
the newest snapshot that is at most one episode behind (docs/07 §7, 12/14
decision). Retention keeps the latest 3, every 25th and the best evaluated
checkpoint (eval_scores.json). CUDA is required; there is no CPU fallback.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile

import torch

from . import retention
from .train import CONFIG, digest, ingest, prepare


def require_cuda(device: str) -> None:
    if not device.startswith("cuda") or not torch.cuda.is_available():
        print(
            "[learner] 경고: CUDA GPU가 없거나 --device가 cuda가 아니다. CPU 학습은 리셋 시간 안에 끝나지 않는다. 실행을 거부한다",
            file=sys.stderr,
        )
        raise SystemExit(2)


def _atomic_json(path: Path, data: dict) -> None:
    with NamedTemporaryFile("w", dir=path.parent, delete=False, suffix=".tmp") as tmp:
        json.dump(data, tmp, indent=2, allow_nan=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


class Service:
    def __init__(
        self,
        run: Path,
        demos: Path,
        *,
        device: str,
        config=CONFIG,
        seed=0,
        policy=None,
        synthetic=False,
    ):
        self.run = Path(run)
        self.online, self.ckpt, self.actor = (
            self.run / d for d in ("online", "ckpt", "actor")
        )
        for folder in (self.online, self.ckpt, self.actor):
            folder.mkdir(parents=True, exist_ok=True)
        identity = self.run / "run_id"
        if not identity.exists():
            if any(self.ckpt.glob("ep*.pt")) or any(self.online.glob("*.npz")):
                raise ValueError("Unbound run folder. Use a fresh directory.")
            with identity.open("x") as file:
                file.write(uuid.uuid4().hex)
        self.run_id = uuid.UUID(hex=identity.read_text()).hex
        self.policy = policy or {"latest": 3, "every": 25}
        numbers = [
            n
            for p in self.ckpt.glob("ep*.pt")
            if (n := retention.episode_number(p)) is not None
        ]
        resume = self.ckpt / f"ep{max(numbers):06d}.pt" if numbers else None
        self.trainer, self.demo_hash, previous = prepare(
            demos,
            self.online,
            resume=resume,
            config=config,
            seed=seed,
            device=device,
            synthetic=synthetic,
        )
        files = sorted(self.online.glob("*.npz"))
        if len(files) < len(previous):
            raise ValueError("Online episodes in the checkpoint history are missing")
        for i, path in enumerate(files[: len(previous)]):
            ingest(self.trainer, path, i, previous, numbered=True)
        # Republish if a crash occurred after the full checkpoint but before latest.json.
        self._publish(self.done, None, 0.0, {}, save=resume is None)

    @property
    def done(self) -> int:
        return len(self.trainer.history)

    def _publish(
        self, count: int, episode, seconds: float, metrics: dict, *, save=True
    ) -> dict:
        name = f"ep{count:06d}.pt"
        if save:
            self.trainer.save(self.ckpt / name, self.demo_hash)
        t = self.trainer
        snapshot = {
            "kind": "actor",
            "run_id": self.run_id,
            "history": t.history,
            "demo_hash": self.demo_hash,
            "alignment_rule": t.alignment_rule,
            "learner": t.learner.actor_state_dict(),
            "setup": t.demos.setup,
            "synthetic": t.synthetic,
            "task": t.task,
            "steps": t.steps,
            "schedule": asdict(t.schedule),
            "episodes": count,
        }
        with NamedTemporaryFile(dir=self.actor, delete=False, suffix=".tmp") as tmp:
            torch.save(snapshot, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, self.actor / name)
        latest = {
            "file": name,
            "sha256": digest(self.actor / name),
            "run_id": self.run_id,
            "episodes": count,
            "updates": t.learner.updates,
            "steps": t.steps,
            "next_mode": t.mode,
            "episode_id": None if episode is None else episode.episode_id,
            "learner_seconds": round(seconds, 3),
            "published": time.time(),
        }
        _atomic_json(self.actor / "latest.json", latest)
        best = retention.best_evaluated(
            self.run / "eval_scores.json", run_id=self.run_id
        )
        for folder in (self.ckpt, self.actor):
            retention.prune(folder, best=best, protect=(count,), **self.policy)
        with (self.run / "learner_log.jsonl").open("a") as log:
            log.write(json.dumps({**latest, **metrics}, allow_nan=False) + "\n")
        return latest

    def poll(self) -> list[dict]:
        """Process every complete online file not yet in the history."""
        published = []
        files = sorted(self.online.glob("*.npz"))
        for i in range(self.done, len(files)):
            start = time.monotonic()
            if files[i].name != f"{i + 1:06d}.npz":
                break  # rsync may deliver the next file first
            ep, metrics, _ = ingest(self.trainer, files[i], i, [], numbered=True)
            published.append(
                self._publish(self.done, ep, time.monotonic() - start, metrics)
            )
        return published


def main(argv=None) -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--demos", type=Path, required=True)
    p.add_argument("--device", default="cuda")
    p.add_argument("--config", type=Path, default=CONFIG)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--poll", type=float, default=0.5)
    args = p.parse_args(argv)
    require_cuda(args.device)
    if not 0 < args.poll < float("inf"):
        raise ValueError("Need a finite positive polling interval")
    args.run.mkdir(exist_ok=True, parents=True)
    lock = (args.run / ".learner.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    service = Service(
        args.run, args.demos, device=args.device, config=args.config, seed=args.seed
    )
    print(
        f"[learner] 시작. 반영된 온라인 에피소드 {service.done}. {args.run / 'online'} 감시 중",
        flush=True,
    )
    while True:
        for latest in service.poll():
            print(json.dumps(latest), flush=True)
        time.sleep(args.poll)


if __name__ == "__main__":
    main()
