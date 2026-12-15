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
    # Measured gripper (1 open, 0 closed). Holding the connector stops the jaws
    # above 0; a drop lets them close further. A reading at or below `empty`
    # therefore means F2. None disables this until set from demo grip values.
    empty: float | None = None

    def __post_init__(self):
        if not (
            0 <= self.close < self.opened <= 1
            and 0 < self.near < self.far < np.inf
            and all(type(n) is int and n > 0 for n in (self.n_on, self.n_off))
            and (self.empty is None or 0 <= self.empty < self.close)
        ):
            raise ValueError("Invalid alignment thresholds")

    def holding(self, left: float) -> bool:
        return left < self.close and (self.empty is None or left > self.empty)


class StageDetector:
    def __init__(self, rule=Rule(), *, require_regrasp=False):
        self.rule = rule
        # Only full runs see the left -> right -> left handover. Jig starts
        # have no such history. Never arm correction at the first left grasp.
        self.phase = 0 if require_regrasp else 3
        self._stable = 0
        self.active = False
        self.failure = ""
        self._on = self._dropped = self._far = 0

    def update(self, state, position_error):
        if self.failure:
            return False
        right, left = finite(state, (16,))[14:]
        d = np.linalg.norm(finite(position_error, (3,)))
        r = self.rule
        if self.phase < 3:
            expected = (
                r.holding(left) and right > r.opened,
                right < r.close and left > r.opened,
                r.holding(left) and right > r.opened,
            )[self.phase]
            self._stable = self._stable + 1 if expected else 0
            if self._stable >= r.n_on:
                self.phase += 1
                self._stable = 0
            if self.phase < 3:
                return False
        if not self.active:
            ready = right > r.opened and r.holding(left) and d < r.near
            self._on = self._on + 1 if ready else 0
            self.active = self._on >= r.n_on
        else:
            self._dropped = 0 if r.holding(left) else self._dropped + 1
            self._far = self._far + 1 if d > r.far else 0
            if self._dropped >= r.n_off or self._far >= r.n_off:
                self.failure = "F2" if self._dropped >= r.n_off else "F4"
                self.active = False
        return self.active
