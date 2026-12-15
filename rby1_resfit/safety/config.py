"""Load configs/safety.yaml. Any null is an undecided value and blocks real execution."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date
from math import isfinite
from pathlib import Path

import numpy as np
import yaml

from ..executor.stage_detector import Rule
from .checks import Limits

DEFAULT = Path(__file__).resolve().parents[1] / "configs/safety.yaml"
UNAPPROVED = ("approved_by", "approved_date")
STAGE_FLOORS = {"dry_seconds": 30.0, "base_only_attempts": 10, "zero_attempts": 10}
MOCK_APPROVER = "mock"
PLACEHOLDERS = (MOCK_APPROVER, "tbd", "todo", "placeholder", "none", "null", "approver")


class Incomplete(ValueError):
    """Undecided ([결정 필요]) entries remain in safety.yaml."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__("[결정 필요] safety.yaml 값이 비어 있다: " + ", ".join(missing))


HOLD_TIME = 1.0  # ADR-041
SECTIONS = ("limits", "gate", "residual", "hold", "reset", "stages")


@dataclass(frozen=True)
class Hold:
    hold_time: float


@dataclass(frozen=True)
class ResetMotion:
    """Slow joint-space reset only (ADR-038). ready_q is right then left, 14 joints."""

    retreat: float
    max_joint_speed: float
    ready_q: np.ndarray
    # Leader-arm teleop: per-command change of the leader reading (the first one against the measured arm).
    # A measured quantity: set it from leader noise and handover speed. [결정 필요]
    teleop_step: np.ndarray


@dataclass(frozen=True)
class Stages:
    dry_seconds: float
    base_only_attempts: int
    zero_attempts: int

    def below_floor(self) -> list[str]:
        """Real-robot minimums (user, 2026-12-15): dry 30 s, base_only 10, zero 10."""
        return [f"{k} < {v:g}" for k, v in STAGE_FLOORS.items() if getattr(self, k) < v]


@dataclass(frozen=True)
class FullTask:
    """robot_run full only: the whole task's envelope and step cap, from pilot_report --port (section 8). [결정 필요]"""

    left_min: np.ndarray  # port frame, like limits.left_*
    left_max: np.ndarray
    right_min: np.ndarray  # robot base, like limits.right_*
    right_max: np.ndarray
    max_steps: int

    def apply(self, limits: Limits) -> Limits:
        return replace(limits, left_min=self.left_min, left_max=self.left_max,
                       right_min=self.right_min, right_max=self.right_max)


@dataclass(frozen=True)
class Residual:
    action_scale: tuple[float, float, float]
    clip_q: float
    rotation_axes: tuple[int, ...]
    rotation_scale: tuple[float, ...]


@dataclass(frozen=True)
class Safety:
    limits: Limits
    rule: Rule
    max_steps: int
    residual: Residual
    hold: Hold
    reset: ResetMotion
    stages: Stages
    full_task: FullTask | None  # None until every full_task value is set
    approved_by: str | None
    approved_date: str | None
    digest: str
    path: str

    @property
    def approved(self) -> bool:
        return isinstance(self.approved_by, str) and bool(self.approved_by.strip()) and _iso(self.approved_date)

    def require_approval(self) -> None:
        name = str(self.approved_by).strip().lower()
        if not self.approved or name in PLACEHOLDERS or "<" in name or "결정 필요" in name:
            raise Incomplete(list(UNAPPROVED))

    def check_learner(self, config) -> None:
        """The checkpoint's residual limits must be the approved ones."""
        r = self.residual
        same = (
            np.allclose(config.action_scale, r.action_scale, rtol=0, atol=1e-12)
            and abs(config.clip_q - r.clip_q) <= 1e-12
            and tuple(config.rotation_axes) == r.rotation_axes
            and np.allclose(config.rotation_scale, r.rotation_scale, rtol=0, atol=1e-12)
        )
        if not same:
            raise ValueError("Learner residual limits differ from safety.yaml residual (approval required)")


def _iso(value) -> bool:
    try:
        date.fromisoformat(str(value).strip())
    except ValueError:
        return False
    return True


def _missing(node, prefix="") -> list[str]:
    if node is None:
        return [prefix.rstrip(".")]
    if isinstance(node, dict):
        return [m for k, v in node.items() for m in _missing(v, f"{prefix}{k}.")]
    return []


def _number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _vector(value, n: int, name: str) -> np.ndarray:
    if not isinstance(value, list) or len(value) != n:
        raise ValueError(f"{name} must list {n} numbers")
    return np.array([_number(v, name) for v in value])


def _arms(node, name: str) -> np.ndarray:
    if not isinstance(node, dict) or set(node) != {"right", "left"}:
        raise ValueError(f"{name} needs right and left")
    return np.r_[_vector(node["right"], 7, f"{name}.right"), _vector(node["left"], 7, f"{name}.left")]


def digest(raw: dict) -> str:
    """Hash of the values, not the file bytes. Approval fields do not change it."""
    values = {k: v for k, v in raw.items() if k not in UNAPPROVED}
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def load_safety(path: Path | str = DEFAULT) -> Safety:
    path = Path(path)
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict) or not set(SECTIONS) <= set(raw):
        raise ValueError(f"{path}: expected sections " + ", ".join(SECTIONS))
    missing = [m for key in SECTIONS for m in _missing(raw[key], key + ".")]
    if missing:
        raise Incomplete(missing)
    lim, gate, res, hold, reset, stages = (raw[k] for k in SECTIONS)
    limits = Limits(
        _arms(lim["torque_nm"], "torque_nm"),
        _arms(lim["current_a"], "current_a"),
        _arms(lim["tracking_rad"], "tracking_rad"),
        _arms(lim["step_rad"], "step_rad"),
        _number(lim["port_speed_mps"], "port_speed_mps"),
        _vector(lim["right_min_m"], 3, "right_min_m"),
        _vector(lim["right_max_m"], 3, "right_max_m"),
        _vector(lim["left_min_m"], 3, "left_min_m"),
        _vector(lim["left_max_m"], 3, "left_max_m"),
        _number(lim["slow_radius_m"], "slow_radius_m"),
        _number(lim["joint_margin_rad"], "joint_margin_rad"),
        _number(lim["max_age_s"], "max_age_s"),
        _number(lim["max_pause_s"], "max_pause_s"),
        _number(lim["over_insertion_m"], "over_insertion_m"),
    )
    empty = gate["empty"]
    if empty is False or empty == "off":  # YAML 1.1 reads a bare off as false
        empty = None
    elif empty is not None:
        empty = _number(empty, "gate.empty")
    for name in ("n_on", "n_off", "max_steps"):
        if type(gate[name]) is not int or gate[name] < 1:
            raise ValueError(f"gate.{name} must be a positive integer")
    rule = Rule(
        _number(gate["close"], "gate.close"),
        _number(gate["opened"], "gate.opened"),
        _number(gate["near_m"], "gate.near_m"),
        _number(gate["far_m"], "gate.far_m"),
        gate["n_on"],
        gate["n_off"],
        empty,
    )
    axes = res["rotation_axes"]
    if not isinstance(axes, list) or not isinstance(res["rotation_scale_rad"], list):
        raise ValueError("residual.rotation_axes and rotation_scale_rad must be lists ([] = off)")
    if any(type(a) is not int or a not in (0, 1, 2) for a in axes) or len(set(axes)) != len(axes):
        raise ValueError("residual.rotation_axes must list distinct axes from 0, 1, 2")
    residual = Residual(
        tuple(_vector(res["action_scale_m"], 3, "action_scale_m").tolist()),
        _number(res["clip_q_rad"], "clip_q_rad"),
        tuple(int(a) for a in axes),
        tuple(_vector(res["rotation_scale_rad"], len(axes), "rotation_scale_rad").tolist()),
    )
    if min(residual.action_scale) <= 0 or residual.clip_q <= 0 or any(s <= 0 for s in residual.rotation_scale):
        raise ValueError("Residual limits must be positive")
    holding = Hold(_number(hold["hold_time_s"], "hold_time_s"))
    if holding.hold_time != HOLD_TIME:
        raise ValueError(f"hold_time_s must be {HOLD_TIME} (ADR-041)")
    if limits.max_pause > holding.hold_time - 0.3:
        # docs/08 §1 #10: a chunk request stall must end before the hold expires.
        raise ValueError("max_pause_s must be at most hold_time_s - 0.3")
    motion = ResetMotion(
        _number(reset["retreat_m"], "retreat_m"),
        _number(reset["max_joint_speed_rad_s"], "max_joint_speed_rad_s"),
        _arms(reset["ready_q"], "ready_q"),
        _arms(reset["teleop_step_rad"], "teleop_step_rad"),
    )
    if np.any(motion.teleop_step <= 0):
        raise ValueError("reset.teleop_step_rad must be positive")
    if min(motion.retreat, motion.max_joint_speed) <= 0:
        raise ValueError("Reset distance and joint speed must be positive")
    for name in ("base_only_attempts", "zero_attempts"):
        if type(stages[name]) is not int or stages[name] < 1:
            raise ValueError(f"stages.{name} must be a positive integer")
    passing = Stages(
        _number(stages["dry_seconds"], "dry_seconds"), stages["base_only_attempts"], stages["zero_attempts"]
    )
    if passing.dry_seconds <= 0:
        raise ValueError("stages.dry_seconds must be positive")
    whole = raw.get("full_task")
    full_task = None
    if isinstance(whole, dict) and whole and not _missing(whole):
        if type(whole["max_steps"]) is not int or whole["max_steps"] < 1:
            raise ValueError("full_task.max_steps must be a positive integer")
        full_task = FullTask(
            *(_vector(whole[k], 3, f"full_task.{k}") for k in ("left_min_m", "left_max_m", "right_min_m", "right_max_m")),
            whole["max_steps"],
        )
        full_task.apply(limits)  # Limits checks min < max
    return Safety(
        limits,
        rule,
        gate["max_steps"],
        residual,
        holding,
        motion,
        passing,
        full_task,
        raw.get("approved_by"),
        None if raw.get("approved_date") is None else str(raw["approved_date"]),
        digest(raw),
        str(path),
    )


def mock_values() -> dict:
    """Permissive values for the robot-free stand-ins only. require_approval() refuses them."""
    seven = lambda v: {"right": [v] * 7, "left": [v] * 7}  # noqa: E731
    return {
        "approved_by": MOCK_APPROVER,
        "approved_date": "2026-12-14",
        "limits": {
            "torque_nm": seven(10.0), "current_a": seven(60.0), "tracking_rad": seven(0.5), "step_rad": seven(0.5),
            "port_speed_mps": 0.2, "slow_radius_m": 0.03,
            "left_min_m": [-0.2, -0.2, -0.2], "left_max_m": [0.2, 0.2, 0.05],
            "right_min_m": [-2.0, -2.0, -2.0], "right_max_m": [2.0, 2.0, 2.0],
            "joint_margin_rad": 0.01, "max_age_s": 0.5, "max_pause_s": 0.5, "over_insertion_m": 0.002,
        },
        "gate": {"close": 0.3, "opened": 0.7, "empty": "off", "near_m": 0.05, "far_m": 0.08, "n_on": 3, "n_off": 5,
                 "max_steps": 60},
        "residual": {"action_scale_m": [0.002, 0.002, 0.003], "clip_q_rad": 0.02, "rotation_axes": [],
                     "rotation_scale_rad": []},
        "hold": {"hold_time_s": HOLD_TIME},
        "reset": {"retreat_m": 0.01, "max_joint_speed_rad_s": 0.3, "ready_q": {
            # plugin READY_RIGHT/READY_LEFT (rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/config_rby1.py:39-40)
            "right": np.deg2rad([15.0, -65.0, -15.0, -115.0, 75.0, -65.0, -5.0]).tolist(),
            "left": np.deg2rad([15.0, 65.0, 15.0, -115.0, -75.0, -65.0, -5.0]).tolist(),
        }, "teleop_step_rad": seven(0.5)},
        "stages": {"dry_seconds": 1.0, "base_only_attempts": 2, "zero_attempts": 2},
    }
