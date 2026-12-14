"""Load configs/safety.yaml. Any null is an undecided value and blocks real execution."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

import numpy as np
import yaml

from ..executor.stage_detector import Rule
from .checks import Limits

DEFAULT = Path(__file__).resolve().parents[1] / "configs/safety.yaml"
UNAPPROVED = ("approved_by", "approved_date")


class Incomplete(ValueError):
    """Undecided ([결정 필요]) entries remain in safety.yaml."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__("[결정 필요] safety.yaml 값이 비어 있다: " + ", ".join(missing))


@dataclass(frozen=True)
class Hold:
    hold_time: float
    stop_minimum_time: float
    stop_hold_time: float


@dataclass(frozen=True)
class ResetMotion:
    retreat: float
    retreat_speed: float
    ready_minimum_time: float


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
    approved_by: str | None
    approved_date: str | None
    digest: str
    path: str

    @property
    def approved(self) -> bool:
        return bool(self.approved_by and str(self.approved_by).strip() and self.approved_date)

    def require_approval(self) -> None:
        if not self.approved:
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
    if not isinstance(raw, dict) or not {"limits", "gate", "residual", "hold", "reset"} <= set(raw):
        raise ValueError(f"{path}: expected limits, gate, residual, hold and reset sections")
    missing = [m for key in ("limits", "gate", "residual", "hold", "reset") for m in _missing(raw[key], key + ".")]
    if missing:
        raise Incomplete(missing)
    lim, gate, res, hold, reset = (raw[k] for k in ("limits", "gate", "residual", "hold", "reset"))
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
    if empty == "off":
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
    residual = Residual(
        tuple(_vector(res["action_scale_m"], 3, "action_scale_m").tolist()),
        _number(res["clip_q_rad"], "clip_q_rad"),
        tuple(int(a) for a in axes),
        tuple(_vector(res["rotation_scale_rad"], len(axes), "rotation_scale_rad").tolist()),
    )
    if min(residual.action_scale) <= 0 or residual.clip_q <= 0 or any(s <= 0 for s in residual.rotation_scale):
        raise ValueError("Residual limits must be positive")
    holding = Hold(*(_number(hold[k], k) for k in ("hold_time_s", "stop_minimum_time_s", "stop_hold_time_s")))
    if min(holding.hold_time, holding.stop_minimum_time, holding.stop_hold_time) <= 0:
        raise ValueError("Hold times must be positive")
    if limits.max_pause > holding.hold_time - 0.3:
        # docs/08 §1 #10: a chunk request stall must end before the hold expires.
        raise ValueError("max_pause_s must be at most hold_time_s - 0.3")
    motion = ResetMotion(*(_number(reset[k], k) for k in ("retreat_m", "retreat_speed_mps", "ready_minimum_time_s")))
    if min(motion.retreat, motion.retreat_speed, motion.ready_minimum_time) <= 0:
        raise ValueError("Reset distances, speed and time must be positive")
    if motion.retreat_speed > limits.port_speed:
        raise ValueError("retreat_speed_mps must not exceed port_speed_mps")
    return Safety(
        limits,
        rule,
        gate["max_steps"],
        residual,
        holding,
        motion,
        raw.get("approved_by"),
        None if raw.get("approved_date") is None else str(raw["approved_date"]),
        digest(raw),
        str(path),
    )
