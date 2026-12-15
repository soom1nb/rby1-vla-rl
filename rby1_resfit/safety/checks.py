"""Reject unsafe proposals without sending commands or guessing unmeasured limits."""

from dataclasses import dataclass

import numpy as np

from ..executor.kinematics import finite


class Rejected(ValueError):
    """A limit or the operator stopped the attempt. After a command, record F8 (reward 0)."""


class SystemFault(Rejected):
    """Stale data, timeout or lost watchdog. Discard the attempt as invalid (x)."""


@dataclass(frozen=True)
class Limits:
    # Explicit per-joint values in right then left order. No live defaults.
    torque: np.ndarray
    current: np.ndarray
    tracking: np.ndarray
    step: np.ndarray
    port_speed: float
    right_min: np.ndarray
    right_max: np.ndarray
    left_min: np.ndarray
    left_max: np.ndarray
    slow_radius: float
    margin: float
    max_age: float
    max_pause: float
    # Allowed EE target depth beyond the measured seated depth (m). Position
    # mode demos can command past the seat, so set it from pilot logs.
    over_insertion: float

    def __post_init__(self):
        for name in ("torque", "current", "tracking", "step"):
            if np.any(finite(getattr(self, name), (14,)) <= 0):
                raise ValueError(f"Nonpositive {name} threshold")
        for low, high in ((self.right_min, self.right_max), (self.left_min, self.left_max)):
            if np.any(finite(low, (3,)) >= finite(high, (3,))):
                raise ValueError("Invalid work envelope")
        if not all(
            0 < v < np.inf
            for v in (
                self.port_speed,
                self.slow_radius,
                self.margin,
                self.max_age,
                self.max_pause,
                self.over_insertion,
            )
        ):
            raise ValueError("Invalid safety limits")


TORQUE_CURRENT = "torque/current"  # dry treats it as blocking: shared, never retyped (F2-06)


def _joints(model, obs, previous, proposed, limits, step):
    q = finite(obs.q, (26,))
    a, prev = finite(proposed, (16,)), finite(previous, (16,))
    if np.any((a[14:] < 0) | (a[14:] > 1)):
        raise Rejected("gripper")
    arms = model.arms
    lo = model.dyn.get_limit_q_lower(model.state)[arms] + limits.margin
    hi = model.dyn.get_limit_q_upper(model.state)[arms] - limits.margin
    if np.any((a[:14] < lo) | (a[:14] > hi) | (q[arms] < lo) | (q[arms] > hi)):
        raise Rejected("joint limit")
    if np.any(np.abs(a[:14] - prev[:14]) > step):
        raise Rejected("step")
    if np.any(np.abs(q[arms] - prev[:14]) > limits.tracking):
        raise Rejected("tracking")
    tau = finite(obs.torque, (26,)) - finite(obs.gravity, (26,))
    if np.any(np.abs(tau[arms]) > limits.torque) or np.any(
        np.abs(finite(obs.current, (26,))[arms]) > limits.current
    ):
        raise Rejected(TORQUE_CURRENT)
    return q, a, prev


def check_reset(model, obs, previous, proposed, limits, *, age, step):
    """Reset and teleop commands (ADR-038): check() without the port workspace and near-port speed.

    `step` caps the per-command joint change below limits.step (max_joint_speed / 30 for scripted moves).
    """
    if not 0 <= age < limits.max_age:
        raise SystemFault("stale observation")
    _joints(model, obs, previous, proposed, limits, np.minimum(limits.step, step))


def check(model, port, obs, previous, proposed, limits, *, age, pause):
    """Validate both arms. Port-frame envelope for left, robot base for right.

    Reject on violation instead of changing the other arm or grippers. The caller
    owns the actual stop and must acquire fresh telemetry after blocking inference.
    """
    if not 0 <= age < limits.max_age or not 0 <= pause < limits.max_pause:
        raise SystemFault("stale observation or policy timeout")
    q, a, prev = _joints(model, obs, previous, proposed, limits, limits.step)
    target = model.target(q, a)
    for position in (q, target):
        xyz = port.error(model.fk(position))[:3]
        right = model.fk(position, right=True)[:3, 3]
        if (
            np.any(xyz < limits.left_min)
            or np.any(xyz > limits.left_max)
            or xyz[2] > port.depth + limits.over_insertion
            or np.any(right < limits.right_min)
            or np.any(right > limits.right_max)
        ):
            raise Rejected("workspace")
    old = port.error(model.fk(model.target(q, prev)))[:3]
    if (
        min(np.linalg.norm(p) for p in (old, xyz, port.error(model.fk(q))[:3])) < limits.slow_radius
        and np.linalg.norm(xyz - old) * 30 > limits.port_speed
    ):
        raise Rejected("near-port speed")
