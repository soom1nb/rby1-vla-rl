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


TERMINAL = ("success", "F0", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8")
ZERO_CHECK = "Nonzero proposal in zero check"  # robot_run marks zero_check by this exact text


class SafetyStop(Rejected):
    """A stop after the first command was sent but before any transition was recorded (F8, no data)."""


class EndAttempt(Exception):
    """Operator ended the attempt before the next transmission. args[0] is the outcome. Nothing was sent."""


class Environment(Protocol):
    """The adapter owns device I/O, stop, operator input and 30 Hz pacing."""

    is_mock: bool
    allow_real: bool

    def watchdog_active(self) -> bool: ...
    def observe(self) -> Observation: ...
    def step(self, command: np.ndarray) -> tuple[np.ndarray, Observation, str]:
        """Return actual post-limit target, next observation, and '', 'success', F0..F8 or 'x'.

        Raise EndAttempt or Rejected only before sending; once sent, return the outcome.
        """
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
    notes=None,
):
    """Alg1 L1-10: one attempt. Train on alignment segments only; full-task evaluation uses a regrasp gate.

    After the first command every Rejected (limit, watchdog load, operator stop) is saved as F8 with
    reward 0. SystemFault and any other exception stop the robot and propagate (invalid, x).
    `notes` (dict) receives f8_reason and alignment_step.
    """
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
    axes, limit = learner.config.rotation_axes, np.array(learner.config.scale)
    notes = {} if notes is None else notes
    stamp = -np.inf
    sent_before = getattr(env, "sent", 0)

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
    # reward 0 on the last sent command. A rejected proposal is not stored: the
    # buffer action is always a command that was sent (docs/07 buffer tuple).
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
        sent_at = None  # K6: the real gap since the last command, whatever filled it
        for t in range(max_steps):
            if version != learner.updates:
                raise RuntimeError("Do not change actor during an episode")
            if gate.active and alignment_step is None:
                policy.reset()
                alignment_step = t
            base = policy.action(obs.state, obs.images)
            pause = policy.latency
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
                        and not full_task  # the whole task goes on with the residual off; the judge decides
                    ):
                        raise Rejected("alignment lost during policy inference")
                    if gate.active and not was_active:
                        policy.reset()
                        alignment_step = t
                        base = policy.action(obs.state, obs.images)
                        pause += policy.latency  # both inferences happen without a command in between
                        chunk = (chunks[-1] if chunks else -1) + 1
                        if pause >= limits.max_pause:
                            raise SystemFault("Alignment policy timeout")
                        if time.monotonic() - obs.timestamp >= limits.max_age:
                            obs = env.observe()
                            feedback(obs, previous, previous)
                            if not gate.update(
                                obs.state, port.error(model.fk(obs.q))[:3]
                            ) and not full_task:
                                raise Rejected("alignment lost during chunk reset")
            except SystemFault:
                raise
            except Rejected as exc:
                if not applied:
                    raise
                outcome = gate.failure or "F8"
                if outcome == "F8":
                    notes["f8_reason"] = str(exc)
                break
            row = (
                np.array(obs.state, copy=True),
                base,
                wrist(obs.images),
                *model.features(obs.q, base, port, axes),
            )
            if mode == "base_only" or not gate.active:
                proposal, dx = base.copy(), np.zeros(len(limit), np.float32)
            else:
                proposal, dx = learner.act(*row, mode=mode, rng=rng)
            if zero_required and (np.any(dx) or not np.array_equal(proposal, base)):
                # A code fault, not a limit stop: after the first command it is invalid (x), never F8 data.
                raise (SystemFault if applied else Rejected)(ZERO_CHECK)
            if (
                not np.isfinite(dx).all()
                or not np.isfinite(proposal).all()
                or not np.array_equal(proposal[:7], base[:7])
                or not np.array_equal(proposal[14:], base[14:])
                or np.shape(dx) != limit.shape
                or np.any(np.abs(dx) > limit + 1e-8)
                or np.max(np.abs(proposal[7:14] - base[7:14]))
                > learner.config.clip_q + 1e-6
            ):
                raise SystemFault("invalid residual")
            try:
                check(
                    model,
                    port,
                    obs,
                    previous,
                    proposal,
                    limits,
                    age=time.monotonic() - obs.timestamp,
                    pause=pause if sent_at is None else max(pause, time.monotonic() - sent_at),
                )
            except SystemFault:
                raise
            except Rejected as exc:
                if not applied:
                    raise
                outcome = "F8"
                notes["f8_reason"] = str(exc)
                break
            try:
                if real and env.watchdog_active() is not True:
                    raise SystemFault("watchdog unavailable")
                sent_at = time.monotonic()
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
            except Rejected as exc:
                # A measured overload after a command is F8 and overrides an operator success label.
                outcome = "F8"
                notes["f8_reason"] = str(exc)
                break
            if outcome == "x":
                return None
            gate.update(obs.state, port.error(model.fk(obs.q))[:3])
            if not (full_task and outcome in ("F0", "F1")) and outcome not in (
                "",
                "success",
                "F2",
                "F3",
                "F4",
                "F5",
                "F6",
                "F7",
                "F8",
            ):
                raise ValueError("Unrecognized operator feedback")
            if gate.failure and full_task:
                notes.setdefault("gate_failure", gate.failure)  # the judge decides the whole task (M2-01, R-07)
            elif gate.failure and outcome not in ("F8", "success"):  # the operator judges full insertion
                outcome = gate.failure
            if not outcome and t + 1 == max_steps:
                outcome = "F7"
            if outcome:
                break
    except SystemFault:
        raise
    except Rejected as exc:
        # Raised from env.step or the watchdog after a command: a safety stop, never discarded.
        if not applied:
            if getattr(env, "sent", 0) > sent_before:
                raise SafetyStop(str(exc)) from exc
            raise
        outcome = "F8"
        notes["f8_reason"] = str(exc)
    finally:
        env.stop()
    if outcome not in TERMINAL:
        raise ValueError("Unrecognized operator feedback")
    if not full_task and outcome in ("F0", "F1"):
        raise ValueError("Pickup and handover failures require full-task mode")
    if outcome == "success" and not full_task and (
        alignment_step is None or alignment_step >= len(applied)
    ):
        raise ValueError("Success without any alignment action")
    notes["alignment_step"] = (
        alignment_step if alignment_step is not None and alignment_step < len(applied) else None
    )
    # No extra inference/command after stop. At terminal discount=0, the last
    # base is only a placeholder. Use the actual final pre-reset observation.
    rows.append(
        (obs.state, base, wrist(obs.images), *model.features(obs.q, base, port, axes))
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
