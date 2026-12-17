"""Rby1 for the RL executor: 1 s command hold (ADR-009, ADR-041) and a cancel_control stop (ADR-036).

The official joint path sends every arm command with a 600 s hold
(LRR/command_builders.py:40), and `build_body_command` never forwards a hold
time, so `_send_joint_action` is replaced here with the same clip, limits and
startup ramp, but `build_limb_command(..., hold_time=hold_time)`. If this
process stops sending, the controller ends the command after `hold_time`.
Each stream command must be acknowledged (RobotCommandFeedback,
rby1-sdk/python/robot.cpp:508-522).

`cancel` is the software stop of docs/08 §2: cancel the stream, then
`cancel_control` (rby1-sdk/include/rby1-sdk/robot.h:329). The arms keep their
position after it (user, 2026-12-15); grippers are untouched. Never use
`disconnect` to stop: it cuts tool flange power and the gripper may drop the
connector (rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:409-413).

`configure` reads the 5 Hz command filter instead of writing it: no
`set_parameter` from this program (plugin rby1.py:441 writes it on connect).
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from lerobot_robot_rby1 import command_builders as cb
from lerobot_robot_rby1.constants import LEFT_ARM_NAMES, RIGHT_ARM_NAMES

from ..safety.checks import SystemFault
from .camera_stamps import pair_color_timestamps
from .recording_rby1 import RecordingRby1

CUTOFF = "joint_position_command.cutoff_frequency"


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


def rby1_config(cfg: dict, mock: bool) -> Any:
    """Rby1Config for the RL executor from robot.yaml (cameras as in recording, no ready move on connect)."""
    import json

    from lerobot.cameras import Cv2Rotation
    from lerobot.cameras.realsense.configuration_realsense import RealSenseCameraConfig
    from lerobot_robot_rby1.config_rby1 import Rby1Config

    from ..data.record_with_stages import cameras_arg

    cams = json.loads(cameras_arg(cfg, allow_placeholder=mock).split("=", 1)[1])
    cameras = {
        name: RealSenseCameraConfig(
            serial_number_or_name=c["serial_number_or_name"],
            fps=30,
            width=c["width"],
            height=c["height"],
            rotation=Cv2Rotation(c["rotation"]),
        )
        for name, c in cams.items()
    }
    return Rby1Config(
        address=cfg["robot"]["address"], model="m", version="1.2", cameras=cameras, move_to_ready_on_connect=False
    )


class HoldRby1(RecordingRby1):
    def __init__(self, config: Any, *, hold_time: float) -> None:
        check_config(config)
        if not (np.isfinite(hold_time) and hold_time > 0):
            raise ValueError("Hold time must be positive")
        super().__init__(config)
        self.hold_time = float(hold_time)
        pair_color_timestamps(self.cameras)  # observation age per frame (rby1_env._camera_time)

    def configure(self) -> None:
        value = self._robot.get_parameter(CUTOFF)
        try:
            ok = float(value) == 5.0
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise RuntimeError(f"{CUTOFF} is {value!r}, expected 5. This program does not write robot parameters")

    def __del__(self) -> None:
        """No disconnect when collected: LeRobot's safety net (lerobot/robots/robot.py:76-85) would cut flange power."""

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
        if self._stream is None:
            self._stream = self._robot.create_command_stream(priority=1)
        feedback = self._stream.send_command(rby.RobotCommandBuilder().set_command(command))
        status = rby.RobotCommandFeedback.Status
        if not feedback.valid or feedback.status not in (status.Initializing, status.Running):
            raise SystemFault("Arm command not acknowledged")

    def _send_joint_action(self, rby: Any, action: dict[str, Any]) -> None:
        now = time.monotonic()
        if self._action_start_time is None:
            self._action_start_time = now
        right = np.clip([action[n] for n in RIGHT_ARM_NAMES], cb.RIGHT_ARM_Q_MIN, cb.RIGHT_ARM_Q_MAX)
        left = np.clip([action[n] for n in LEFT_ARM_NAMES], cb.LEFT_ARM_Q_MIN, cb.LEFT_ARM_Q_MAX)
        self._send_arms(rby, right, left, self._ramp_minimum_time(now), self.hold_time)

    def cancel(self) -> None:
        """Software stop: end the stream and the control. The next command opens a new stream."""
        stream, self._stream = self._stream, None
        try:
            if stream is not None:
                stream.cancel()
        finally:
            if not self._robot.cancel_control():
                raise SystemFault("SDK did not confirm control cancellation")

    def controller_ok(self) -> bool:
        import rby1_sdk as rby

        state = self._robot.get_control_manager_state().state
        return state == rby.ControlManagerState.State.Enabled
