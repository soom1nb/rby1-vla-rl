"""Attach one frozen actor snapshot to a separately supplied environment."""

from pathlib import Path

import numpy as np
import torch

from .episode_runner import collect
from .pi05_client import ChunkPolicy


class BaseOnly:
    """Keep the same proposal checks without creating a learner or loading RL data."""

    updates = 0

    def __init__(self, site=None):
        from ..rl.learner import LearnerConfig

        self.config = (
            LearnerConfig(action_scale=tuple(site.action_scale), clip_q=site.clip_q)
            if site
            else LearnerConfig()
        )

    def act(self, *args, **kwargs):
        raise RuntimeError("Base-only mode cannot request a residual")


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
    full_task=False,
):
    """Load only at an episode boundary. Save one atomic NPZ unless marked invalid.

    Supply a new file name for each attempt. Held-out evaluation files are not
    accepted by the trainer. Production device setup and resets belong to env.
    """
    output = Path(output)
    if output.suffix != ".npz" or output.exists() or output.is_symlink():
        raise ValueError("Expected a new .npz path")
    if mode not in ("train", "base_only", "eval"):
        raise ValueError("Unknown session mode")
    if checkpoint is None:
        if mode != "base_only" or not getattr(infer, "checkpoint_id", None):
            raise ValueError("Only base_only can use a bound π0.5 client alone")
        agent = BaseOnly(getattr(getattr(env, "hw", None), "site", None))
        if real and env.is_mock:
            raise ValueError("Mock cannot be real")
    else:
        data = torch.load(checkpoint, map_location="cpu", weights_only=True)
        ckpt_id, calibration_id = data["setup"]
        if calibration_id != port.id or env.is_mock is not data["synthetic"]:
            raise ValueError("Calibration or mock flag differs from checkpoint")
        if not data["synthetic"] and data["task"] != prompt:
            raise ValueError("Task prompt differs from the demonstration prompt")
        if real and (env.is_mock or infer.checkpoint_id != ckpt_id):
            raise ValueError("Frozen π0.5 checkpoint mismatch")
        if mode == "train":
            mode = (
                "warmup"
                if data["steps"] < data["schedule"]["learning_starts"]
                else "explore"
            )
        from ..rl.learner import Learner

        agent = Learner.from_state_dict(data["learner"], device=device)
    policy = ChunkPolicy(infer, prompt)
    try:
        if real and hasattr(env, "arm"):
            env.arm(agent.config)
        ep = collect(
            env,
            policy,
            agent,
            model,
            port,
            limits,
            episode_id=output.stem,
            checkpoint_id=ckpt_id,
            max_steps=max_steps,
            mode=mode,
            rule=rule,
            real=real,
            full_task=full_task,
            rng=np.random.default_rng(seed),
        )
    finally:
        if real and hasattr(env, "arm"):
            env.stop()
    if ep is not None:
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
            return base, base.copy(), np.zeros(3, np.float32)
        command, dx = self.actor.act(
            obs.state,
            base,
            wrist(obs.images),
            *self.model.features(obs.q, base, self.port),
            mode="eval",
        )
        return base, command, dx
