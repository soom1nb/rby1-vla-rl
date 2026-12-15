"""Rby1 subclass that keeps the SDK state used by each observation.

`Rby1.get_observation` fetches one `RobotState` (LRR/rby1.py:538) and always passes it to
`_read_ee_observation(obs, state)` (LRR/rby1.py:550). Overriding that hook captures the exact
state behind each observation without another gRPC call and without changing dataset features.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import numpy as np
from lerobot_robot_rby1.constants import (
    GRIPPER_NAMES,
    LEFT_ARM_NAMES,
    LEFT_ARM_Q_MAX,
    LEFT_ARM_Q_MIN,
    RIGHT_ARM_NAMES,
    RIGHT_ARM_Q_MAX,
    RIGHT_ARM_Q_MIN,
)
from lerobot_robot_rby1.rby1 import Rby1

from rby1_resfit.data.stage_recorder import STATE_FIELDS

COMMAND_KEYS = RIGHT_ARM_NAMES + LEFT_ARM_NAMES + GRIPPER_NAMES
_LOW = np.r_[RIGHT_ARM_Q_MIN, LEFT_ARM_Q_MIN, 0, 0]
_HIGH = np.r_[RIGHT_ARM_Q_MAX, LEFT_ARM_Q_MAX, 1, 1]


@dataclass
class StateSample:
    obs_wall_time: float
    state_time: float
    arrays: dict[str, np.ndarray]


def _to_epoch(t: Any) -> float:
    if hasattr(t, "timestamp"):
        return float(t.timestamp())
    try:
        return float(t)
    except (TypeError, ValueError):
        return float("nan")


def sample_from_state(state: Any, obs_wall_time: float) -> StateSample:
    arrays = {name: np.asarray(getattr(state, name), dtype=np.float64).copy() for name in STATE_FIELDS}
    return StateSample(obs_wall_time, _to_epoch(getattr(state, "timestamp", float("nan"))), arrays)


CUTOFF = "joint_position_command.cutoff_frequency"


class RecordingRby1(Rby1):
    def __init__(self, config: Any) -> None:
        super().__init__(config)
        self._resfit_lock = threading.Lock()
        self._resfit_last: StateSample | None = None
        self._resfit_obs_count = 0
        self._resfit_sent: tuple[int, dict] | None = None

    def configure(self) -> None:
        """Read-only: the plugin's configure() writes the 5 Hz cutoff to the robot DB. Check it instead."""
        value = self._robot.get_parameter(CUTOFF)
        try:
            ok = float(value) == 5.0
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise RuntimeError(f"{CUTOFF} is {value!r}, expected 5. This program does not write robot parameters")

    def _send_command(self, command: dict) -> dict:
        return super().send_action(command)

    def send_action(self, action: dict) -> dict:
        # Older UPC plugins return the input even when the SDK builder clips it.
        # Pass the same limits explicitly so our dataset can log the sent target.
        values = np.asarray([action[k] for k in COMMAND_KEYS], dtype=float)
        if values.shape != (16,) or not np.isfinite(values).all():
            raise ValueError("expected finite, scalar RB-Y1 targets")
        command = dict(zip(COMMAND_KEYS, np.clip(values, _LOW, _HIGH).tolist(), strict=True))
        sent = self._send_command(command)
        self._resfit_sent = self._resfit_obs_count, sent.copy()
        return sent

    def resfit_take_command(self, names: list[str]) -> np.ndarray:
        pair, self._resfit_sent = self._resfit_sent, None
        if pair is None or pair[0] != self._resfit_obs_count or list(names) != COMMAND_KEYS:
            raise RuntimeError("missing sent target for observation or unexpected action layout")
        return np.asarray([pair[1][k] for k in names], dtype=np.float32)

    def _read_ee_observation(self, obs: dict[str, Any], state: Any) -> None:
        try:
            sample = sample_from_state(state, time.time())
        except Exception:
            logging.getLogger(__name__).exception("[resfit] state capture failed")
            sample = None
        with self._resfit_lock:
            self._resfit_last = sample
            self._resfit_obs_count += 1
        super()._read_ee_observation(obs, state)

    def resfit_latest(self) -> tuple[StateSample | None, int]:
        with self._resfit_lock:
            return self._resfit_last, self._resfit_obs_count

    def resfit_arm_idx(self) -> tuple[np.ndarray, np.ndarray]:
        if self._model is None:
            return np.array([], dtype=int), np.array([], dtype=int)
        return np.asarray(self._model.right_arm_idx, dtype=int), np.asarray(
            self._model.left_arm_idx, dtype=int
        )
