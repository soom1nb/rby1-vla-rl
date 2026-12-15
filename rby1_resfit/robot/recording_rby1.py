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


class RecordingRby1(Rby1):
    _command_keys = COMMAND_KEYS

    def __init__(self, config: Any) -> None:
        super().__init__(config)
        self._command_keys = list(self.action_features)
        self._resfit_lock = threading.Lock()
        self._resfit_last: StateSample | None = None
        self._resfit_obs_count = 0
        self._resfit_sent: tuple[int, dict] | None = None

    def _send_command(self, command: dict) -> dict:
        return super().send_action(command)

    def send_action(self, action: dict) -> dict:
        # Older UPC plugins return the input even when the SDK builder clips it.
        # Pass the same limits explicitly so our dataset can log the sent target.
        names = self._command_keys
        values = np.asarray([action[k] for k in names], dtype=float)
        if values.shape != (len(names),) or not np.isfinite(values).all():
            raise ValueError("expected finite, scalar RB-Y1 targets")
        if names == COMMAND_KEYS:
            values = np.clip(values, _LOW, _HIGH)
        # Nonstandard layouts (e.g. one arm) use the plugin's own named
        # limits and returned targets, never the 16-channel project's offsets.
        command = dict(zip(names, values.tolist(), strict=True))
        sent = self._send_command(command)
        self._resfit_sent = self._resfit_obs_count, sent.copy()
        return sent

    def resfit_take_command(self, names: list[str]) -> np.ndarray:
        pair, self._resfit_sent = self._resfit_sent, None
        if pair is None or pair[0] != self._resfit_obs_count or list(names) != self._command_keys:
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
