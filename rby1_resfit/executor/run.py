"""Robot-free integration check and replay of a trained actor on recorded frames."""

import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch

from ..rl.learner import Learner, LearnerConfig
from ..rl.replay import Episode
from ..rl.train import Schedule, Trainer
from ..safety.checks import Limits
from .episode_runner import Observation, collect
from .kinematics import ModelM, Port
from .pi05_client import ChunkPolicy


class Mock:
    """Synthetic kinematic observations and scripted labels, not contact simulation."""

    is_mock = True

    def __init__(self, model, outcome="success", steps=5):
        self.model, self.outcome, self.steps = model, outcome, steps
        self.count = 0
        self.stopped = False
        self.state = np.array(
            [0.7, -0.5, -0.1, -2.0, -0.1, 0.4, 0.6, 0.7, 0.5, -0.1, -2.0, 0.1, 0.4, -0.6, 1.0, 0.0],
            np.float32,
        )
        self.frames = {
            "front": np.zeros((48, 64, 3), np.uint8),
            "left": np.ones((64, 48, 3), np.uint8),
            "right": np.full((64, 48, 3), 127, np.uint8),
        }

    def observe(self):
        q = self.model.target(np.zeros(26), self.state)
        return Observation(
            self.state.copy(),
            self.frames,
            q,
            np.zeros(26),
            np.zeros(26),
            np.zeros(26),
            time.monotonic(),
            True,
        )

    def step(self, command):
        if self.stopped:
            raise RuntimeError("Stopped")
        self.state = command.copy()
        self.count += 1
        return command.copy(), self.observe(), self.outcome if self.count == self.steps else ""

    def stop(self):
        self.stopped = True


def mock_setup(model):
    home = Mock(model)
    pose = model.fk(home.observe().q)
    port = Port(pose[:3, 3], pose[:3, :3], pose[:3, :3], 0.02)
    # Synthetic tolerances exist only inside this fixture.
    limits = Limits(
        *(np.ones(14) for _ in range(4)),
        1.0,
        -np.ones(3) * 2,
        np.ones(3) * 2,
        -np.ones(3) * 0.1,
        np.ones(3) * 0.1,
        0.03,
        0.05,
        5.0,
        1.0,
        0.002,
    )
    policy = ChunkPolicy(lambda *_: np.tile(home.state, (40, 1)), "mock left insertion")
    return port, limits, policy


def smoke(output):
    torch.set_num_threads(1)
    output.mkdir(parents=True, exist_ok=False)
    model = ModelM()
    port, limits, policy = mock_setup(model)
    cfg = LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=2)
    args = {"model": model, "policy": policy, "port": port, "limits": limits, "checkpoint_id": "mock-only"}
    demo = collect(Mock(model), learner=Learner(cfg), mode="base_only", rng=None, episode_id="demo", **args)
    demo.save(output / "demo.npz")
    trainer = Trainer(
        [demo], cfg, Schedule(batch_size=4, learning_starts=5, critic_warmup=1, capacity=100), synthetic=True
    )
    metrics = {}
    for i, outcome in enumerate(("F5", "success")):
        ep = collect(
            Mock(model, outcome),
            learner=trainer.learner,
            mode=trainer.mode,
            rng=trainer.rng,
            episode_id=f"mock_{i}",
            **args,
        )
        ep.save(output / f"{ep.episode_id}.npz")
        metrics = trainer.add(ep)
    trainer.save(output / "mock.pt", "mock-only")
    result = shadow(output / "mock.pt", output / "demo.npz", output / "shadow.npz")
    if "actor_loss" not in metrics or not np.isfinite(list(metrics.values())).all():
        raise RuntimeError("Missing or invalid actor update")
    return dict(
        mock=True,
        steps=trainer.steps,
        updates=trainer.learner.updates,
        actor_loss=metrics["actor_loss"],
        critic_loss=metrics["critic_loss"],
        **result,
    )


def shadow(checkpoint, episode, output):
    ckpt = torch.load(checkpoint, map_location="cpu", weights_only=True)
    ep = Episode.load(episode)
    if ckpt["setup"] != (ep.checkpoint_id, ep.calibration_id) or ckpt["synthetic"] != (ep.source == "mock"):
        raise ValueError("Replay setup mismatch")
    actor = Learner.from_state_dict(ckpt["learner"])
    proposals, offsets = [], []
    for t in range(len(ep)):
        a, dx = actor.act(
            ep.state[t], ep.base[t], ep.images[t], ep.pose_error[t], ep.jpinv[t], ep.rotation[t]
        )
        proposals.append(a)
        offsets.append(dx)
    commands = np.stack(proposals)
    delta = commands - ep.base[:-1]
    if np.any(delta[:, :7]) or np.any(delta[:, 14:]) or np.max(np.abs(delta)) > actor.config.clip_q + 1e-6:
        raise RuntimeError("Unexpected residual outside left correction limits")
    with output.open("xb") as f:
        np.savez(
            f,
            proposals=commands,
            dx_res=np.stack(offsets),
            base=ep.base[:-1],
            calibration_id=ep.calibration_id,
            checkpoint_id=ep.checkpoint_id,
            version=actor.updates,
        )
    return {"max_joint_delta": float(np.max(np.abs(delta))), "other_channels_changed": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="mode", required=True)
    cmds.add_parser("smoke").add_argument("--output", required=True, type=Path)
    replay = cmds.add_parser("shadow")
    for flag in ("checkpoint", "episode", "output"):
        replay.add_argument("--" + flag, type=Path, required=True)
    args = vars(parser.parse_args())
    fn = smoke if args.pop("mode") == "smoke" else shadow
    print(json.dumps(fn(**args), indent=2))
