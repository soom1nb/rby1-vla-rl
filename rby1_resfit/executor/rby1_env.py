"""RB-Y1 adapter for the synchronous executor (episode_runner.Environment).

One long-lived connection per session: the gripper homes on connect and loses
power on disconnect, so attempts and resets share this object. Between
attempts the last stop target is re-sent inside its hold time (never the
re-measured pose, which would ratchet down under gravity).

Reset (docs/09 §2, operator key t): slow retreat along port -z, the official
ready pose, the leader arm's own reset to the matching pose, then leader
teleoperation with the plugin's startup ramp until the operator presses r.
The leader gripper drives a robot gripper only after its value comes within
GRIP_CATCH of the held gripper command, so taking over cannot drop the connector.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

import numpy as np

from ..safety.checks import Rejected, SystemFault, check
from .episode_runner import Observation
from .kinematics import finite
from .pi05_client import CAMERAS, JOINTS

# Async camera reads return the newest frame, at most about one frame old.
CAMERA_AGE = 1 / 30
GRIP_CATCH = 0.15
# SDK q26 indices of the right then left arm (ModelM.arms), the Limits order.
ARMS = np.arange(10, 24)


class Rby1Env:
    def __init__(
        self,
        robot,
        operator,
        *,
        mock: bool,
        allow_real: bool,
        commands: bool,
        fps: int = 30,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        say: Callable[[str], None] = print,
        phase: Callable[[str], None] = lambda name: None,
    ):
        if type(mock) is not bool or type(allow_real) is not bool or type(commands) is not bool:
            raise TypeError("mock, allow_real and commands must be explicit booleans")
        self.robot, self.operator = robot, operator
        self.is_mock = mock
        # collect() sends commands only when this is True. dry passes commands=False.
        self.allow_real = allow_real and commands and not mock
        self.commands = commands
        self.period = 1.0 / fps
        self.clock, self.sleep, self.say, self.phase = clock, sleep, say, phase
        self._count = -1
        self._tick: float | None = None
        self._held: np.ndarray | None = None
        self._held_at = -math.inf
        self._grip: np.ndarray | None = None
        self.sent = 0

    # ----- Environment protocol -------------------------------------------------

    def watchdog_active(self) -> bool:
        """Software side of Q10: key terminal alive, connected, short hold configured."""
        return bool(
            self.robot.is_connected
            and self.operator.alive
            and 0 < self.robot.hold_time <= 2.0
        )

    def observe(self) -> Observation:
        start = self.clock()
        raw = self.robot.get_observation()
        sample, count = self.robot.resfit_latest()
        if sample is None or count == self._count:
            raise SystemFault("no fresh robot state with this observation")
        self._count = count
        arrays = sample.arrays
        state = np.array([raw[k] for k in JOINTS], dtype=np.float32)
        return Observation(
            state,
            {k: raw[k] for k in CAMERAS},
            finite(arrays["position"], (26,)),
            finite(arrays["torque"], (26,)),
            finite(arrays["gravity"], (26,)),
            finite(arrays["current"], (26,)),
            start - CAMERA_AGE,
        )

    def step(self, command):
        if not self.commands:
            raise Rejected("This session does not send commands")
        command = finite(command, (16,))
        self.robot.send_action(dict(zip(JOINTS, command.tolist(), strict=True)))
        final = self.robot.resfit_take_command(list(JOINTS))
        self.sent += 1
        self._held, self._grip = None, np.array(final[14:], dtype=np.float64)
        self.pace()
        return final, self.observe(), self.operator.outcome()

    def stop(self) -> None:
        """Software stop: hold the measured arm pose, keep the grippers. No-op if nothing was sent."""
        self._tick = None
        if self.commands and self.sent:
            self._held = np.asarray(self.robot.hold_here())
            self._held_at = self.clock()

    # ----- Between attempts -------------------------------------------------------

    def pace(self) -> None:
        """Wait for the next 30 Hz tick."""
        now = self.clock()
        self._tick = now + self.period if self._tick is None else self._tick + self.period
        delay = self._tick - now
        if delay > 0:
            self.sleep(delay)
        else:
            self._tick = now  # late (chunk inference). Resynchronize, never burst.

    def grip_target(self, state) -> np.ndarray:
        """Last commanded gripper targets. Re-commanding the measured jaw position would loosen the grip."""
        if self._grip is not None:
            return self._grip.copy()
        return np.where(np.asarray(state[14:]) < 0.5, 0.0, 1.0)

    def keep_holding(self) -> None:
        """Re-send the stop target within half its hold time while idle."""
        if self._held is None or not self.commands:
            return
        if self.clock() - self._held_at >= self.robot.stop_hold_time / 2:
            self.robot.hold_target(self._held)
            self._held_at = self.clock()

    def hold_now(self) -> None:
        if self.commands:
            self._held = np.asarray(self.robot.hold_here())
            self._held_at = self.clock()

    def idle(self, seconds: float) -> None:
        end = self.clock() + seconds
        while self.clock() < end:
            self.keep_holding()
            self.sleep(min(0.1, max(0.0, end - self.clock())))

    def retreat(self, model, port, limits, distance: float, speed: float) -> str:
        """Move hand B straight back along port -z. Return '' or the reason it stopped."""
        if not self.commands:
            return "no commands in this session"
        obs = self.observe()
        x = port.error(model.fk(obs.q))[:3]
        if x[2] <= -0.9 * distance:
            return ""  # already behind the mouth by (about) the retreat distance
        if np.any(x[:2] < limits.left_min[:2]) or np.any(x[:2] > limits.left_max[:2]) or x[2] < limits.left_min[2]:
            return ""  # not in front of the port: nothing to back out of
        command = np.r_[obs.q[model.right], obs.q[model.left], self.grip_target(obs.state)]
        steps = max(1, math.ceil(distance / (speed * self.period)))
        dz = distance / steps
        previous = command.copy()
        try:
            for _ in range(steps):
                if self.operator.stopped or self.operator.quit:
                    raise Rejected("operator stop")
                # All three port angles held: back straight out without tilting the connector.
                _, inverse, R = model.features(obs.q, command, port, (0, 1, 2))
                command[7:14] += inverse[:, :3] @ (R @ np.array([0.0, 0.0, -dz]))
                check(model, port, obs, previous, command, limits, age=self.clock() - obs.timestamp, pause=0.0)
                previous, obs, _ = self.step(command.astype(np.float32))
                command = previous.astype(np.float64).copy()
        except Rejected as exc:
            self.stop()
            return str(exc)
        self.stop()
        return ""

    def ready(self, minimum_time: float) -> None:
        """Official ready pose for the robot (blocking), the leader arm follows in teleop_until_start."""
        self.robot.move_to_ready_pose(minimum_time=minimum_time)
        self.hold_now()

    def teleop_until_start(self, teleop, limits, *, timeout: float | None = None) -> str:
        """Leader arm drives the robot until r. Return 'start', 'stop' or 'quit'."""
        teleop.request_reset()
        while not teleop.is_reset_complete():
            if self.operator.quit:
                return "quit"
            self.keep_holding()
            self.sleep(0.05)
        self.robot.restart_ramp()
        engaged = {"right_gripper_0": False, "left_gripper_0": False}
        started = self.clock()
        self.say("[run] 텔레옵 중. 시작 조건을 만든 뒤 r")
        self.phase("teleop")
        while True:
            if self.operator.quit:
                self.hold_now()
                return "quit"
            if self.operator.stopped:
                self.hold_now()
                return "stop"
            if self.operator.take("start"):
                self.hold_now()
                return "start"
            if timeout is not None and self.clock() - started > timeout:
                self.hold_now()
                return "timeout"
            obs = self.observe()
            tau = np.abs(obs.torque - obs.gravity)[ARMS]
            if np.any(tau > limits.torque) or np.any(np.abs(obs.current[ARMS]) > limits.current):
                self.hold_now()
                self.say("[run] 텔레옵 중 토크·전류 한계 초과. 정지했다. t로 다시 시작")
                return "stop"
            action = dict(teleop.get_action())
            held = self.grip_target(obs.state)
            for i, name in enumerate(("right_gripper_0", "left_gripper_0")):
                if not engaged[name] and abs(action[name] - held[i]) < GRIP_CATCH:
                    engaged[name] = True
                    self.say(f"[run] {name} 리더 연결")
                if not engaged[name]:
                    action[name] = float(held[i])
            self.robot.send_action(action)
            final = self.robot.resfit_take_command(list(JOINTS))
            self.sent += 1
            self._held, self._grip = None, np.array(final[14:], dtype=np.float64)
            self.pace()
