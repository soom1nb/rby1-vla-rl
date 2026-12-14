"""Rby1 for the RL executor: short command hold (ADR-009) and an in-place stop.

The official joint path sends every arm command with a 600 s hold
(LRR/command_builders.py:40), and `build_body_command` never forwards a hold
time, so `_send_joint_action` is replaced here with the same clip, limits and
startup ramp, but `build_limb_command(..., hold_time=hold_time)`. If this
process stops sending, the controller ends the command after `hold_time`.
What the arm does after expiry is checked on hardware (docs/08 §3).

`hold_here` is the software stop of docs/08 §2: one command to the measured
arm positions, grippers untouched. Never use `disconnect` to stop, because it
removes tool flange power and the gripper may drop the connector.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from lerobot_robot_rby1 import command_builders as cb
from lerobot_robot_rby1.constants import LEFT_ARM_NAMES, RIGHT_ARM_NAMES

from .recording_rby1 import RecordingRby1


def check_config(config: Any) -> None:
    """Position-mode joint control of both arms and grippers only (ADR-022)."""
    wrong = {
        "action_mode": (config.action_mode, "joint"),
        "use_impedance": (config.use_impedance, False),
        "use_mobile_base": (config.use_mobile_base, False),
        "use_torso": (config.use_torso, False),
        "use_right_arm": (config.use_right_arm, True),
        "use_left_arm": (config.use_left_arm, True),
        "use_gripper": (config.use_gripper, True),
        "use_torque": (config.use_torque, False),
        "move_to_ready_on_connect": (config.move_to_ready_on_connect, False),
    }
    bad = [f"{k}={v!r} (need {want!r})" for k, (v, want) in wrong.items() if v != want]
    if bad:
        raise ValueError("Unsupported RB-Y1 config for the RL executor: " + ", ".join(bad))


class HoldRby1(RecordingRby1):
    def __init__(self, config: Any, *, hold_time: float, stop_minimum_time: float, stop_hold_time: float) -> None:
        check_config(config)
        if not all(np.isfinite(v) and v > 0 for v in (hold_time, stop_minimum_time, stop_hold_time)):
            raise ValueError("Hold and stop times must be positive")
        super().__init__(config)
        self.hold_time = float(hold_time)
        self.stop_minimum_time = float(stop_minimum_time)
        self.stop_hold_time = float(stop_hold_time)

    def restart_ramp(self) -> None:
        """The next command starts the plugin's slow startup ramp again (teleop takeover)."""
        self._action_start_time = None

    def _limb(self, rby: Any, idx: Any, q: np.ndarray, minimum_time: float, hold: float) -> Any:
        return cb.build_limb_command(
            rby,
            position=q,
            velocity_limit=self._max_qdot[idx],
            acceleration_limit=self._max_qddot[idx] * self._config.acceleration_limit_scale,
            minimum_time=minimum_time,
            use_impedance=False,
            hold_time=hold,
        )

    def _send_arms(self, rby: Any, right: np.ndarray, left: np.ndarray, minimum_time: float, hold: float) -> None:
        model = self._model
        body = rby.BodyComponentBasedCommandBuilder()
        body.set_right_arm_command(self._limb(rby, model.right_arm_idx, right, minimum_time, hold))
        body.set_left_arm_command(self._limb(rby, model.left_arm_idx, left, minimum_time, hold))
        command = rby.ComponentBasedCommandBuilder().set_body_command(body)
        self._stream.send_command(rby.RobotCommandBuilder().set_command(command))

    def _send_joint_action(self, rby: Any, action: dict[str, Any]) -> None:
        now = time.monotonic()
        if self._action_start_time is None:
            self._action_start_time = now
        right = np.clip([action[n] for n in RIGHT_ARM_NAMES], cb.RIGHT_ARM_Q_MIN, cb.RIGHT_ARM_Q_MAX)
        left = np.clip([action[n] for n in LEFT_ARM_NAMES], cb.LEFT_ARM_Q_MIN, cb.LEFT_ARM_Q_MAX)
        self._send_arms(rby, right, left, self._ramp_minimum_time(now), self.hold_time)

    def hold_here(self) -> np.ndarray:
        """Command the measured arm positions with the stop timing. Grippers keep their target."""
        q = np.asarray(self._robot.get_state().position, dtype=float)
        model = self._model
        return self.hold_target(np.r_[q[model.right_arm_idx], q[model.left_arm_idx]])

    def hold_target(self, arms: np.ndarray) -> np.ndarray:
        """Re-send a fixed 14D arm target (right, left) with the stop timing."""
        import rby1_sdk as rby

        arms = np.asarray(arms, dtype=float)
        if arms.shape != (14,) or not np.isfinite(arms).all():
            raise ValueError("Expected a finite 14D arm target")
        right = np.clip(arms[:7], cb.RIGHT_ARM_Q_MIN, cb.RIGHT_ARM_Q_MAX)
        left = np.clip(arms[7:], cb.LEFT_ARM_Q_MIN, cb.LEFT_ARM_Q_MAX)
        self._send_arms(rby, right, left, self.stop_minimum_time, self.stop_hold_time)
        return np.r_[right, left]

    def controller_ok(self) -> bool:
        import rby1_sdk as rby

        state = self._robot.get_control_manager_state().state
        return state == rby.ControlManagerState.State.Enabled
