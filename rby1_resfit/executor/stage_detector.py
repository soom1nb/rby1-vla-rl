"""Causal alignment gate shared by both policies. See docs/04 §2-1."""

from dataclasses import dataclass

import numpy as np

from .kinematics import finite


@dataclass(frozen=True)
class Rule:
    close: float = 0.3
    opened: float = 0.7
    near: float = 0.05
    far: float = 0.08
    n_on: int = 3
    n_off: int = 5

    def __post_init__(self):
        if not (
            0 <= self.close < self.opened <= 1
            and 0 < self.near < self.far < np.inf
            and all(type(n) is int and n > 0 for n in (self.n_on, self.n_off))
        ):
            raise ValueError("Invalid alignment thresholds")


class StageDetector:
    def __init__(self, rule=Rule()):
        self.rule = rule
        self.active = False
        self.failure = ""
        self._on = self._dropped = self._far = 0

    def update(self, state, position_error):
        if self.failure:
            return False
        right, left = finite(state, (16,))[14:]
        d = np.linalg.norm(finite(position_error, (3,)))
        r = self.rule
        if not self.active:
            ready = right > r.opened and left < r.close and d < r.near
            self._on = self._on + 1 if ready else 0
            self.active = self._on >= r.n_on
        else:
            self._dropped = self._dropped + 1 if left >= r.close else 0
            self._far = self._far + 1 if d > r.far else 0
            if self._dropped >= r.n_off or self._far >= r.n_off:
                self.failure = "F2" if self._dropped >= r.n_off else "F4"
                self.active = False
        return self.active
