"""RB-Y1 adapter for the synchronous executor (episode_runner.Environment).

One long-lived connection per session: the gripper homes on connect and loses
power on disconnect, so attempts and resets share this object. A stop is
`cancel_control` (ADR-036); the arms keep their position after it.

Real commands need the independent watchdog (ADR-037), armed by the caller for
each attempt and each reset; `s` reaches it at once through Operator.on_stop.
Every reset and teleop command passes check_reset (ADR-038).

Reset (docs/09 §2, operator key t): retreat along port -z (target joints from
J⁺ once), then the ready pose from safety.yaml, both as slow linear joint
moves; then the leader arm's own reset to the matching pose and leader
teleoperation with the plugin's startup ramp until the operator presses r.
The leader gripper drives a robot gripper only after its value comes within
GRIP_CATCH of the held gripper command, so taking over cannot drop the connector.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable

import numpy as np

from ..safety.checks import Rejected, SystemFault, check_reset
from .episode_runner import EndAttempt, Observation
from .kinematics import finite
from .pi05_client import CAMERAS, JOINTS

# Async camera reads return the newest frame, at most about one frame old.
CAMERA_AGE = 1 / 30
GRIP_CATCH = 0.15


class Rby1Env:
    def __init__(
        self,
        robot,
        operator,
        *,
        mock: bool,
        allow_real: bool,
        commands: bool,
        watchdog: Callable[[], object] | None = None,
        grip_close: float | None = None,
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
        self._state_time = -math.inf
        self._tick: float | None = None
        self._grip: np.ndarray | None = None
        self._moving = False
        self.sent = 0
        self.make_watchdog, self.watchdog = watchdog, None
        self.grip_close = grip_close  # gate.close = pilot_report g_close
        operator.on_stop = self.interrupt

    # ----- Environment protocol -------------------------------------------------

    def watchdog_active(self) -> bool:
        """Key terminal alive, connected, 1 s hold, and an armed watchdog (Rejected on s or overload)."""
        if self.watchdog is not None:
            self.watchdog.require()
        return bool(
            self.robot.is_connected
            and self.operator.alive
            and self.robot.hold_time == 1.0
            and (self.is_mock or self.watchdog is not None)
        )

    def observe(self) -> Observation:
        start = self.clock()
        raw = self.robot.get_observation()
        sample, count = self.robot.resfit_latest()
        # The plugin increments count even when the SDK repeats the previous state.
        # Never join that old state to a newly acquired camera frame.
        if (
            sample is None
            or count <= self._count
            or not math.isfinite(sample.state_time)
            or sample.state_time <= self._state_time
        ):
            raise SystemFault("missing, repeated or reversed SDK state timestamp")
        self._count, self._state_time = count, sample.state_time
        arrays = sample.arrays
        state = np.array([raw[k] for k in JOINTS], dtype=np.float32)
        oldest = start - CAMERA_AGE if self.is_mock else min(start, self._camera_time(raw))
        self.beat()
        return Observation(
            state,
            {k: raw[k] for k in CAMERAS},
            finite(arrays["position"], (26,)),
            finite(arrays["torque"], (26,)),
            finite(arrays["gravity"], (26,)),
            finite(arrays["current"], (26,)),
            oldest,
        )

    def _camera_time(self, raw) -> float:
        """Use the timestamp paired under the camera lock with exactly this RGB frame."""
        now = time.perf_counter()
        stamps = []
        for name in CAMERAS:
            pair = getattr(self.robot.cameras.get(name), "last_color_read", None)
            if pair is None or pair[0] is not raw.get(name):
                raise SystemFault(f"{name}: camera frame timestamp mismatch")
            stamp = pair[1]
            if not isinstance(stamp, float) or not math.isfinite(stamp) or stamp > now:
                raise SystemFault(f"{name}: invalid camera timestamp")
            stamps.append(stamp)
        return self.clock() - (time.perf_counter() - min(stamps))

    def step(self, command):
        """A key pressed since the last command ends the attempt before this one is sent."""
        verdict = self.operator.outcome()
        if verdict:
            raise EndAttempt(verdict)
        final = self._send(command)
        self.pace()
        return final, self.observe(), self.operator.outcome()

    def stop(self) -> None:
        """Software stop: cancel_control. No-op if nothing was sent since the last stop."""
        self._tick = None
        if self._moving:
            self.robot.cancel()
            self._moving = False  # only after a confirmed cancel, so a failed stop is retried

    # ----- Watchdog ---------------------------------------------------------------

    def arm(self, *, check_only: bool = False) -> None:
        """Start the watchdog before real commands. dry arms it with check_only to verify it (F2-13)."""
        if self.is_mock or not (self.commands or check_only) or self.watchdog is not None:
            return
        if self.make_watchdog is None:
            raise Rejected("Real commands need the independent watchdog")
        dog = self.make_watchdog()
        try:
            dog.arm()
        except BaseException:
            try:
                dog.close()
            except Exception as exc:  # noqa: BLE001 - the arm failure below is the one to report
                self.say(f"[run] watchdog 정리 실패: {exc}")
            raise
        self.watchdog = dog

    def disarm(self) -> None:
        dog, self.watchdog = self.watchdog, None
        if dog is not None:
            dog.close()

    def interrupt(self) -> None:
        if self.watchdog is not None:
            self.watchdog.interrupt.set()

    def beat(self) -> None:
        if self.watchdog is not None:
            self.watchdog.beat()

    # ----- Commands -----------------------------------------------------------------

    def _send(self, command) -> np.ndarray:
        if not self.commands:
            raise Rejected("This session does not send commands")
        if not self.is_mock and not self.allow_real:
            raise Rejected("Real commands are not enabled for this session")
        command = finite(command, (16,))
        if self.watchdog is not None:
            self.watchdog.require()
        elif not self.is_mock:
            raise Rejected("Real commands need an armed watchdog")
        if self.operator.stopped or self.operator.quit:
            raise Rejected("operator stop")
        self._moving = True
        try:
            self.robot.send_action(dict(zip(JOINTS, command.tolist(), strict=True)))
        except SystemFault:
            if self.watchdog is not None:
                self.watchdog.require()  # the watchdog's cancel can reject this send: that stop is F8 (G-04)
            raise
        final = self.robot.resfit_take_command(list(JOINTS))
        self.sent += 1
        self._grip = np.array(final[14:], dtype=np.float64)
        return final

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
        if self.grip_close is None:
            raise SystemFault("gripper threshold (safety.yaml gate.close) not set")
        return np.where(np.asarray(state[14:]) < self.grip_close, 0.0, 1.0)

    def idle(self, seconds: float) -> None:
        end = self.clock() + seconds
        while self.clock() < end:
            self.beat()
            self.sleep(min(0.1, max(0.0, end - self.clock())))

    # ----- Between attempts -------------------------------------------------------

    def move_joints(self, model, limits, target, speed: float) -> str:
        """Linear joint move of both arms at <= speed rad/s, grippers held. '' or the reason it stopped."""
        if not self.commands:
            return "no commands in this session"
        target = finite(target, (14,))
        obs = self.observe()
        start = obs.state[:14].astype(np.float64)
        grip = self.grip_target(obs.state)
        cap = speed * self.period
        steps = max(1, math.ceil(np.max(np.abs(target - start)) / cap))
        previous = obs.state.astype(np.float64)
        try:
            for i in range(1, steps + 1):
                if self.operator.stopped or self.operator.quit:
                    raise Rejected("operator stop")
                command = np.r_[start + (target - start) * i / steps, grip]
                check_reset(model, obs, previous, command, limits, age=self.clock() - obs.timestamp, step=cap + 1e-6)
                previous = np.asarray(self._send(command), dtype=np.float64)
                self.pace()
                obs = self.observe()
        except SystemFault:
            self.stop()
            raise
        except Rejected as exc:
            self.stop()
            return str(exc)
        except Exception:
            self.stop()
            raise
        self.stop()
        return ""

    def retreat(self, model, port, limits, distance: float, speed: float) -> str:
        """Move hand B straight back along port -z by `distance`. Return '' or the reason it stopped."""
        if not self.commands:
            return "no commands in this session"
        obs = self.observe()
        x = port.error(model.fk(obs.q))[:3]
        if x[2] <= -0.9 * distance:
            return ""  # already behind the mouth by (about) the retreat distance
        if np.any(x[:2] < limits.left_min[:2]) or np.any(x[:2] > limits.left_max[:2]) or x[2] < limits.left_min[2]:
            return ""  # not in front of the port: nothing to back out of
        # All three port angles held: back straight out without tilting the connector.
        _, inverse, R = model.features(obs.q, obs.state, port, (0, 1, 2))
        target = obs.state[:14].astype(np.float64)
        target[7:] += inverse[:, :3] @ (R @ np.array([0.0, 0.0, -distance]))
        return self.move_joints(model, limits, target, speed)

    def ready(self, model, limits, ready_q, speed: float) -> str:
        """safety.yaml reset.ready_q for both arms (torso and head stay). '' or the reason it stopped."""
        return self.move_joints(model, limits, ready_q, speed)

    def teleop_until_start(self, teleop, model, limits, *, step=None, timeout: float | None = None) -> str:
        """Leader arm drives the robot until r. Return 'start', 'stop', 'quit' or 'timeout'.

        `step` is safety.yaml reset.teleop_step_rad: leader readings (and, first, the measured arm) set it.
        """
        try:
            return self._teleop(teleop, model, limits, timeout, limits.step if step is None else step)
        except Exception:
            self.stop()
            raise

    def _teleop(self, teleop, model, limits, timeout, step):
        if self.operator.quit or self.operator.stopped:
            return "quit" if self.operator.quit else "stop"
        teleop.request_reset()
        while not teleop.is_reset_complete():
            if self.operator.quit or self.operator.stopped:
                return "quit" if self.operator.quit else "stop"
            self.beat()
            self.sleep(0.05)
        self.robot.restart_ramp()
        engaged = {"right_gripper_0": False, "left_gripper_0": False}
        started = self.clock()
        self.operator.wait_for_request(teleop=True)
        self.say("[run] 텔레옵 중. 시작 조건을 만든 뒤 r")
        self.phase("teleop")
        previous = None
        while True:
            if self.operator.quit:
                self.stop()
                return "quit"
            if self.operator.stopped:
                self.stop()
                return "stop"
            if self.operator.take("start"):
                self.stop()
                return "start"
            if timeout is not None and self.clock() - started > timeout:
                self.stop()
                return "timeout"
            obs = self.observe()
            if previous is None:
                previous = obs.state.astype(np.float64)
            action = dict(teleop.get_action())
            held = self.grip_target(obs.state)
            for i, name in enumerate(("right_gripper_0", "left_gripper_0")):
                if not engaged[name] and abs(action[name] - held[i]) < GRIP_CATCH:
                    engaged[name] = True
                    self.say(f"[run] {name} 리더 연결")
                if not engaged[name]:
                    action[name] = float(held[i])
            command = np.array([action[k] for k in JOINTS], dtype=np.float64)
            try:
                check_reset(model, obs, previous, command, limits, age=self.clock() - obs.timestamp, step=step)
            except SystemFault:
                self.stop()
                raise
            except Rejected as exc:
                self.stop()
                self.say(f"[run] 텔레옵 중 리셋 검사 위반({exc}). 정지했다. t로 다시 시작")
                return "stop"
            previous = np.asarray(self._send(command), dtype=np.float64)
            self.pace()
