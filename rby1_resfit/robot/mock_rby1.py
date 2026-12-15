"""Robot-free stand-ins for recording tests (mock mode, ADR-010/024).

`MockRecordingRby1` keeps the real Rby1 features and capture path but never opens a gRPC
connection, camera or gripper. `MockTeleop` produces joint targets for the record loop. `MockHoldRby1` and `MockLeader`
stand in for the RL executor's robot and leader arm.
"""

from __future__ import annotations

import datetime
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import lerobot_robot_rby1.rby1 as rby1_module
import numpy as np
from lerobot.teleoperators.teleoperator import Teleoperator
from lerobot_robot_rby1.config_rby1 import READY_LEFT, READY_RIGHT

from .hold_rby1 import HoldRby1
from .recording_rby1 import RecordingRby1


class _MockCamera:
    def __init__(self, cfg: Any) -> None:
        self.cfg = cfg
        self.is_connected = False
        self._n = 0
        self.latest_timestamp: float | None = None  # perf_counter capture time, as LeRobot cameras keep

    def connect(self, warmup: bool = True) -> None:
        self.is_connected = True

    def async_read(self, timeout_ms: float = 200) -> np.ndarray:
        self._n += 1
        img = np.zeros((self.cfg.height, self.cfg.width, 3), dtype=np.uint8)
        img[..., 0] = self._n % 256
        img[: 8 + self._n % 32, :, 1] = 255
        self.latest_timestamp = time.perf_counter()
        self.last_color_read = (img, self.latest_timestamp)
        return img

    read = async_read

    def disconnect(self) -> None:
        self.is_connected = False


class MockRecordingRby1(RecordingRby1):
    def __init__(self, config: Any) -> None:
        original = rby1_module.make_cameras_from_configs
        rby1_module.make_cameras_from_configs = lambda cfgs: {k: _MockCamera(c) for k, c in cfgs.items()}
        try:
            super().__init__(config)
        finally:
            rby1_module.make_cameras_from_configs = original
        self._mock_cmd: dict[str, float] = {}
        self._mock_t0 = time.time()

    def connect(self, calibrate: bool = True) -> None:
        import rby1_sdk as rby

        self._model = rby.Model_M()
        for cam in self.cameras.values():
            cam.connect()
        self._is_connected = True

    def get_observation(self) -> dict[str, Any]:
        model = self._model
        dof = model.robot_dof
        q = np.zeros(dof)
        q[model.right_arm_idx] = [self._mock_cmd.get(f"right_arm_{i}", READY_RIGHT[i]) for i in range(7)]
        q[model.left_arm_idx] = [self._mock_cmd.get(f"left_arm_{i}", READY_LEFT[i]) for i in range(7)]
        t = time.time() - self._mock_t0
        torque = 2.0 * np.sin(t + np.arange(dof)) + 0.05 * np.random.randn(dof)
        state = SimpleNamespace(
            timestamp=datetime.datetime.now(),
            position=q,
            velocity=np.zeros(dof),
            torque=torque,
            current=torque / 0.1,
            gravity=np.full(dof, 0.5),
            target_position=q.copy(),
        )
        obs: dict[str, Any] = {}
        self._read_group(obs, state.position, model, "")
        if self._config.use_velocity:
            self._read_group(obs, state.velocity, model, ".vel")
        if self._config.use_torque:
            self._read_group(obs, state.torque, model, ".torque")
        self._read_ee_observation(obs, state)
        if self._config.use_gripper:
            obs["right_gripper_0"] = float(self._mock_cmd.get("right_gripper_0", 1.0))
            obs["left_gripper_0"] = float(self._mock_cmd.get("left_gripper_0", 1.0))
        for key, cam in self.cameras.items():
            obs[key] = cam.async_read()
        return obs

    def _send_command(self, action: dict[str, Any]) -> dict[str, Any]:
        self._mock_cmd = {k: float(v) for k, v in action.items()}
        return action

    def disconnect(self) -> None:
        for cam in self.cameras.values():
            cam.disconnect()
        self._is_connected = False


class MockTeleop(Teleoperator):
    name = "resfit_mock_teleop"

    def __init__(self, config: Any, action_features: dict[str, Any]) -> None:
        super().__init__(config)
        self._features = action_features
        self._connected = False
        self._t0 = time.time()

    @property
    def action_features(self) -> dict:
        return self._features

    @property
    def feedback_features(self) -> dict:
        return {}

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self, calibrate: bool = True) -> None:
        self._connected = True

    @property
    def is_calibrated(self) -> bool:
        return True

    def calibrate(self) -> None:
        pass

    def configure(self) -> None:
        pass

    def get_action(self) -> dict[str, Any]:
        t = time.time() - self._t0
        action: dict[str, Any] = {}
        for i in range(7):
            action[f"right_arm_{i}"] = float(READY_RIGHT[i] + 0.05 * np.sin(0.5 * t + i))
            action[f"left_arm_{i}"] = float(READY_LEFT[i] + 0.05 * np.sin(0.7 * t + i))
        action["right_gripper_0"] = 0.0 if (t % 6.0) < 3.0 else 1.0
        action["left_gripper_0"] = 1.0 if (t % 6.0) < 2.0 else 0.0
        return {k: v for k, v in action.items() if k in self._features}

    def send_feedback(self, feedback: dict[str, Any]) -> None:
        pass

    def disconnect(self) -> None:
        self._connected = False


class MockHoldRby1(HoldRby1, MockRecordingRby1):
    """HoldRby1 without a robot: commands set the mock joints, stops are counted.

    Torque noise comes from MockRecordingRby1 (about 2 Nm, current = torque / 0.1).
    """

    def __init__(self, config: Any, **timing: float) -> None:
        super().__init__(config, **timing)
        self.cancels = 0
        self.ramp_restarts = 0

    def set_pose(self, right=None, left=None, grippers=None) -> None:
        for side, values in (("right", right), ("left", left)):
            if values is not None:
                self._mock_cmd.update({f"{side}_arm_{i}": float(v) for i, v in enumerate(values)})
        if grippers is not None:
            self._mock_cmd.update(right_gripper_0=float(grippers[0]), left_gripper_0=float(grippers[1]))

    def cancel(self) -> None:
        self.cancels += 1

    def restart_ramp(self) -> None:
        self.ramp_restarts += 1

    def controller_ok(self) -> bool:
        return True


class MockLeader:
    """Leader arm stand-in: a fixed pose that the reset sync reaches immediately."""

    def __init__(self, action: dict[str, float]) -> None:
        self.action = dict(action)
        self.resets = 0

    def request_reset(self) -> None:
        self.resets += 1

    def is_reset_complete(self) -> bool:
        return True

    def get_action(self) -> dict[str, float]:
        return dict(self.action)


def mock_robot(hold_time: float = 1.0, grippers=(1.0, 0.0)) -> MockHoldRby1:
    """Connected MockHoldRby1 at the plugin ready pose with the robot.yaml camera layout."""
    import yaml

    from .hold_rby1 import rby1_config

    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs/robot.yaml").read_text())
    robot = MockHoldRby1(rby1_config(cfg, mock=True), hold_time=hold_time)
    robot.connect()
    robot.set_pose(grippers=grippers)
    return robot


def mock_leader(grippers=(1.0, 0.0)) -> MockLeader:
    action = {f"right_arm_{i}": float(v) for i, v in enumerate(READY_RIGHT)}
    action.update({f"left_arm_{i}": float(v) for i, v in enumerate(READY_LEFT)})
    action.update(right_gripper_0=float(grippers[0]), left_gripper_0=float(grippers[1]))
    return MockLeader(action)
