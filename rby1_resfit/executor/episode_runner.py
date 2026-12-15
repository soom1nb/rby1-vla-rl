"""One synchronous insertion attempt with external environment and operator feedback."""

import time
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from ..rl.replay import Episode
from ..safety.checks import Rejected, SystemFault, check
from .kinematics import finite
from .pi05_client import CAMERAS, PREFIX, Pi05, rgb, wrist
from .stage_detector import Rule, StageDetector


@dataclass(frozen=True)
class Observation:
    state: np.ndarray
    images: dict
    q: np.ndarray
    torque: np.ndarray
    gravity: np.ndarray
    current: np.ndarray
    # Monotonic acquisition time of the oldest input, including the cameras.
    timestamp: float


class Invalidated(Exception):
    """Operator invalidated the trial without an overload."""


class EndAttempt(Exception):
    """Operator ended the attempt between transmissions. No new action was sent."""


class Environment(Protocol):
    """The adapter owns device I/O, stop, operator input and 30 Hz pacing."""

    is_mock: bool
    allow_real: bool

    def watchdog_active(self) -> bool: ...
    def observe(self) -> Observation: ...
    def step(self, command: np.ndarray) -> tuple[np.ndarray, Observation, str]:
        """Return actual post-limit target, next observation, and '', 'success', F2..F8 or 'x'."""
        ...

    def stop(self) -> None: ...


def _validate(obs, model):
    state = finite(obs.state, (16,))
    if not np.allclose(state[:14], finite(obs.q, (26,))[model.arms], atol=1e-5, rtol=0):
        raise ValueError("State and telemetry disagree")
    if np.any((state[14:] < 0) | (state[14:] > 1)):
        raise ValueError("Invalid gripper state")
    for camera in CAMERAS:
        rgb(obs.images[camera])


def collect(
    env: Environment,
    policy,
    learner,
    model,
    port,
    limits,
    *,
    mode,
    rng,
    episode_id,
    checkpoint_id,
    max_steps=450,
    rule=None,
    real=False,
    full_task=False,
    start_check=None,
    video=None,
    zero_required=False,
):
    """Train on alignment segments only. Full-task evaluation uses a regrasp gate."""
    if full_task and mode not in ("base_only", "eval"):
        raise ValueError("Full-task trajectories must not enter insertion replay")
    if (
        mode not in ("base_only", "eval", "warmup", "explore")
        or type(max_steps) is not int
        or max_steps < 1
    ):
        raise ValueError("Invalid mode or duration")
    if type(env.is_mock) is not bool or type(real) is not bool or env.is_mock == real:
        raise Rejected("Environment and explicit real opt-in disagree")
    if real:
        if env.allow_real is not True or env.watchdog_active() is not True:
            raise Rejected(
                "An independent stop watchdog and enabled configuration are required"
            )
        if (
            not isinstance(policy.infer, Pi05)
            or policy.infer.checkpoint_id != checkpoint_id
            or policy.infer.timeout_ms * 2 / 1000 >= limits.max_pause
        ):
            raise Rejected(
                "Require a checkpoint-bound client with a bounded send and receive timeout"
            )
    if not episode_id.strip() or not checkpoint_id.strip():
        raise ValueError("Missing provenance")
    rule = rule or Rule()
    gate = StageDetector(rule, require_regrasp=full_task)
    chunks, chunk = [], -1
    alignment_step = None if full_task else 0
    rows, applied, offsets = [], [], []
    version = learner.updates
    stamp = -np.inf

    def feedback(sample, previous, sent):
        nonlocal stamp
        _validate(sample, model)
        if not np.isfinite(sample.timestamp) or sample.timestamp <= stamp:
            raise SystemFault("duplicate or reordered observation")
        stamp = sample.timestamp
        if start_check is not None and not applied:
            start_check(sample)
        if video is not None:
            video(sample, len(applied))
        check(
            model,
            port,
            sample,
            previous,
            sent,
            limits,
            age=time.monotonic() - stamp,
            pause=0.0,
        )
        if real and env.watchdog_active() is not True:
            raise SystemFault("watchdog unavailable")

    # docs/08 §2: a limit stop after the first command is an F8 failure with
    # reward 0. Dropping it would hide exactly the residuals that push too hard.
    # System faults and rejections before any command still raise.
    outcome = ""
    try:
        for _ in range(rule.n_on):
            obs = env.observe()
            feedback(obs, obs.state, obs.state)
            gate.update(obs.state, port.error(model.fk(obs.q))[:3])
        if not full_task and not gate.active:
            raise Rejected("alignment start condition")
        policy.reset()
        previous = obs.state.copy()
        for t in range(max_steps):
            if version != learner.updates:
                raise RuntimeError("Do not change actor during an episode")
            if gate.active and alignment_step is None:
                policy.reset()
                alignment_step = t
            base = policy.action(obs.state, obs.images)
            if t == alignment_step or (t - (alignment_step or 0)) % PREFIX == 0:
                chunk += 1
            if policy.latency >= limits.max_pause:
                raise SystemFault("policy timeout")
            try:
                if time.monotonic() - obs.timestamp >= limits.max_age:
                    # Chunk inference may take several control cycles. Re-read
                    # measurements before computing the residual or checking limits.
                    obs = env.observe()
                    feedback(obs, previous, previous)
                    was_active = gate.active
                    if (
                        not gate.update(obs.state, port.error(model.fk(obs.q))[:3])
                        and was_active
                    ):
                        raise Rejected("alignment lost during policy inference")
                    if gate.active and not was_active:
                        policy.reset()
                        alignment_step = t
                        base = policy.action(obs.state, obs.images)
                        chunk = (chunks[-1] if chunks else -1) + 1
                        if policy.latency >= limits.max_pause:
                            raise SystemFault("Alignment policy timeout")
                        if time.monotonic() - obs.timestamp >= limits.max_age:
                            obs = env.observe()
                            feedback(obs, previous, previous)
                            if not gate.update(
                                obs.state, port.error(model.fk(obs.q))[:3]
                            ):
                                raise Rejected("alignment lost during chunk reset")
            except SystemFault:
                raise
            except Rejected:
                if not applied:
                    raise
                outcome = gate.failure or "F8"
                break
            row = (
                np.array(obs.state, copy=True),
                base,
                wrist(obs.images),
                *model.features(obs.q, base, port),
            )
            if mode == "base_only" or not gate.active:
                proposal, dx = base.copy(), np.zeros(3, np.float32)
            else:
                proposal, dx = learner.act(*row, mode=mode, rng=rng)
            if zero_required and (np.any(dx) or not np.array_equal(proposal, base)):
                raise Rejected("Nonzero proposal in zero check")
            if (
                not np.array_equal(proposal[:7], base[:7])
                or not np.array_equal(proposal[14:], base[14:])
                or np.any(np.abs(dx) > np.array(learner.config.action_scale) + 1e-8)
                or np.max(np.abs(proposal[7:14] - base[7:14]))
                > learner.config.clip_q + 1e-6
            ):
                raise Rejected("invalid residual")
            try:
                check(
                    model,
                    port,
                    obs,
                    previous,
                    proposal,
                    limits,
                    age=time.monotonic() - obs.timestamp,
                    pause=policy.latency,
                )
            except SystemFault:
                raise
            except Rejected:
                if not applied:
                    raise
                outcome = "F8"
                break
            try:
                if real and env.watchdog_active() is not True:
                    raise SystemFault("watchdog unavailable")
                final, obs, outcome = env.step(proposal.copy())
            except EndAttempt as end:
                outcome = end.args[0]
                if not applied or outcome == "x":
                    return None
                break
            chunks.append(chunk)
            last, previous = previous, finite(final, (16,)).copy()
            rows.append(row)
            applied.append(previous)
            offsets.append(dx)
            if obs.timestamp <= stamp:
                raise ValueError("stale post-action observation")
            try:
                feedback(obs, last, previous)
                check(
                    model,
                    port,
                    obs,
                    previous,
                    previous,
                    limits,
                    age=time.monotonic() - stamp,
                    pause=0.0,
                )
            except SystemFault:
                raise
            except Rejected:
                # A terminal overload always overrides an operator success label.
                if (
                    stamp != obs.timestamp
                    or not 0 <= time.monotonic() - stamp < limits.max_age
                ):
                    raise
                outcome = "F8"
                break
            if outcome == "x":
                return None
            gate.update(obs.state, port.error(model.fk(obs.q))[:3])
            if not (full_task and outcome in ("F0", "F1")) and outcome not in (
                "",
                "success",
                "failure",
                "F2",
                "F3",
                "F4",
                "F5",
                "F6",
                "F7",
                "F8",
            ):
                raise ValueError("Unrecognized operator feedback")
            if gate.failure and outcome != "F8":
                outcome = gate.failure
            if not outcome and t + 1 == max_steps:
                outcome = "F7"
            if outcome:
                break
    except SystemFault:
        raise
    except Invalidated:
        return None
    except Rejected:
        if not applied:
            raise
        outcome = "F8"
    finally:
        if outcome == "F8" and real:
            env.safety_stop = True
        env.stop()
    if getattr(env, "keys", None) is not None:
        if outcome == "F8" or getattr(env, "safety_stop", False):
            outcome = "F8"
            env.keys.finish(stopped=True)
        else:
            decision = env.keys.finish()
            if decision == "x":
                return None
            if decision == "F8" or outcome == "failure":
                outcome = decision
    if not full_task and outcome in ("F0", "F1"):
        raise ValueError("Pickup and handover failures require full-task mode")
    if outcome == "success" and (
        alignment_step is None or alignment_step >= len(applied)
    ):
        raise Rejected("No alignment action before success")
    if full_task:
        env.alignment_step = (
            alignment_step
            if alignment_step is not None and alignment_step < len(applied)
            else None
        )
    # No extra inference/command after stop. At terminal discount=0, the last
    # base is only a placeholder. Use the actual final pre-reset observation.
    rows.append(
        (obs.state, base, wrist(obs.images), *model.features(obs.q, base, port))
    )
    states, bases, images, poses, inverses, rotations = map(
        np.stack, zip(*rows, strict=True)
    )
    reward = np.zeros(len(applied), np.float32)
    reward[-1] = outcome == "success"
    return Episode(
        states,
        bases,
        np.stack(applied),
        reward,
        outcome != "F7",
        outcome == "F7",
        images,
        poses,
        inverses,
        rotations,
        checkpoint_id,
        episode_id,
        weights_version=version,
        dx_res=np.stack(offsets),
        chunk_idx=np.asarray(chunks),
        source="mock"
        if env.is_mock
        else ("evaluation" if mode in ("base_only", "eval") else "online"),
        failure_code="" if reward[-1] else outcome,
        calibration_id=port.id,
    )
