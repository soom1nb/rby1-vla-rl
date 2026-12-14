"""Strict site configuration. Never inherit synthetic limits on a device."""

from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np
import yaml

from ..executor.stage_detector import Rule
from .checks import Limits, Rejected

CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def _mapping(data, keys, label):
    if not isinstance(data, dict) or set(data) != set(keys):
        raise ValueError(f"Missing or unknown fields in {label}")
    return data


def _number(x, name, size=None):
    a = np.asarray(x)
    if (
        a.dtype.kind not in "iuf"
        or a.shape != (() if size is None else (size,))
        or not np.isfinite(a).all()
    ):
        raise ValueError(f"Set measured value for {name}")
    return a.astype(float) if size else float(x)


def _int(n, key):
    if type(n) is not int or n < 1:
        raise ValueError(f"Expected a positive integer for {key}")
    return n


@dataclass(frozen=True)
class Site:
    limits: Limits
    rule: Rule
    open_rad: np.ndarray
    closed_rad: np.ndarray
    max_step: np.ndarray
    action_scale: np.ndarray
    clip_q: float
    max_steps: int
    timeout_ms: int
    allow_real: bool

    @classmethod
    def load(cls, path, port_id, policy_id, *, real):
        cfg = yaml.safe_load(Path(path).read_text())
        _mapping(
            cfg,
            (
                "allow_real",
                "calibration_id",
                "checkpoint_id",
                "hold_time",
                "max_steps",
                "policy_timeout_ms",
                "gripper",
                "residual",
                "rule",
                "limits",
            ),
            "site",
        )
        if type(cfg["allow_real"]) is not bool or (
            real and cfg["allow_real"] is not True
        ):
            raise Rejected(
                "Physical control disabled. Review the measured site configuration."
            )
        if (
            not port_id
            or not policy_id
            or (cfg["calibration_id"], cfg["checkpoint_id"]) != (port_id, policy_id)
        ):
            raise Rejected("Site calibration or frozen checkpoint mismatch")
        if _number(cfg["hold_time"], "hold_time") != 1.0:
            raise ValueError("This adapter uses 1 s control hold")
        g = _mapping(cfg["gripper"], ("open_rad", "closed_rad", "max_step"), "gripper")
        opened, closed, change = (
            _number(g[k], k, 2) for k in ("open_rad", "closed_rad", "max_step")
        )
        if np.any(closed - opened <= 1e-6) or np.any((change <= 0) | (change > 1)):
            raise ValueError("Invalid gripper encoder span or step")
        r = _mapping(cfg["residual"], ("action_scale", "clip_q"), "residual")
        scale, clip = (
            _number(r["action_scale"], "action_scale", 3),
            _number(r["clip_q"], "clip_q"),
        )
        if min(scale) <= 0 or clip <= 0:
            raise ValueError("Invalid residual caps")
        rule = _mapping(cfg["rule"], (f.name for f in fields(Rule)), "rule")
        rule = Rule(
            **{
                k: _int(v, k) if k.startswith("n_") else _number(v, k)
                for k, v in rule.items()
            }
        )
        values = _mapping(cfg["limits"], (f.name for f in fields(Limits)), "limits")
        sizes = {name: 14 for name in ("torque", "current", "tracking", "step")}
        sizes.update(
            {name: 3 for name in ("left_min", "left_max", "right_min", "right_max")}
        )
        limits = Limits(**{k: _number(v, k, sizes.get(k)) for k, v in values.items()})
        timeout = _int(cfg["policy_timeout_ms"], "policy_timeout_ms")
        if (
            not 2 * timeout / 1000 < limits.max_pause < 0.7
            or limits.max_age > limits.max_pause
        ):
            raise ValueError(
                "Insufficient time margin for observations, policy or watchdog"
            )
        return cls(
            limits,
            rule,
            opened,
            closed,
            change,
            scale,
            clip,
            _int(cfg["max_steps"], "max_steps"),
            timeout,
            cfg["allow_real"],
        )

    def check_actor(self, cfg):
        if (
            not np.array_equal(cfg.action_scale, self.action_scale)
            or cfg.clip_q != self.clip_q
        ):
            raise Rejected("Actor limits differ from approved residual caps")
