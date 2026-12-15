"""Robot side of the executor without hardware: operator keys, hold commands, stop, resets, watchdog."""

import json
import multiprocessing as mp
import os
import sys
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock as Stub
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.episode_runner import EndAttempt
from rby1_resfit.executor.kinematics import ModelM, Port
from rby1_resfit.executor.operator import Operator
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.robot import hold_rby1
from rby1_resfit.robot.hold_rby1 import HoldRby1, check_config
from rby1_resfit.robot.mock_rby1 import mock_leader, mock_robot
from rby1_resfit.safety.checks import Rejected, SystemFault
from rby1_resfit.safety.config import load_safety
from rby1_resfit.safety.watchdog import Watchdog
from rby1_resfit.tests.test_safety_config import write_safety

QUIET = {"say": lambda _: None}


def ready_port(robot, model) -> Port:
    robot.get_observation()
    pose = model.fk(np.asarray(robot.resfit_latest()[0].arrays["position"]))
    return Port(pose[:3, 3], pose[:3, :3], pose[:3, :3], 0.02)


class FakeDog:
    def __init__(self):
        self.interrupt = mp.Event()
        self.armed = self.beats = self.closed = 0

    def arm(self):
        self.armed += 1

    def require(self):
        if self.interrupt.is_set():
            raise Rejected("Operator stop or joint load limit exceeded")

    def beat(self):
        self.require()
        self.beats += 1

    def close(self):
        self.closed += 1


class OperatorTests(unittest.TestCase):
    def test_keys(self):
        op = Operator(**QUIET)
        for ch in "05":
            op.on_key(ch)
        self.assertEqual(op.outcome(), "F5")
        op.on_key("1")
        self.assertEqual(op.outcome(), "success")
        op.on_key("s")
        self.assertEqual(op.outcome(), "F8")  # s overrides a success key
        op.on_key("0")
        op.on_key("9")
        self.assertEqual(op.take_verdict(), "success")
        op.on_key("r")
        op.begin()
        self.assertTrue(op.stopped)
        self.assertFalse(op.take("start"))
        op.wait_for_request()
        op.on_key("r")
        op.on_key("s")
        self.assertFalse(op.take("start"))
        op.on_key("t")
        self.assertTrue(op.take("reset"))
        self.assertFalse(op.stopped)
        op.on_key("q")
        self.assertTrue(op.quit)
        self.assertEqual(op.outcome(), "x")

    def test_closed_terminal_is_quit(self):
        alive = [True]
        op = Operator(alive=lambda: alive[0], **QUIET)
        self.assertFalse(op.quit)
        alive[0] = False
        self.assertTrue(op.quit)
        self.assertEqual(op.outcome(), "x")

    def test_stop_wins_over_later_keys_and_reaches_the_watchdog(self):
        for seq, result in (("0s", "F8"), ("0q", "x"), ("sx", "F8"), ("sq", "F8"), ("s1", "F8")):
            op = Operator(**QUIET)
            stops = []
            op.on_stop = lambda stops=stops: stops.append(1)
            for ch in seq:
                op.on_key(ch)
            self.assertEqual(op.outcome(), result, seq)
            self.assertEqual(len(stops), seq.count("s"))

    def test_pickup_and_handover_codes_only_in_full_task(self):
        for full in (True, False):
            for code in "01":
                op = Operator(full_task=full, **QUIET)
                op.on_key("0")
                op.on_key(code)
                self.assertEqual(op.outcome(), "F" + code if full else "")


class HoldCommandTests(unittest.TestCase):
    def setUp(self):
        self.robot = mock_robot()
        self.robot._max_qdot, self.robot._max_qddot = np.ones(26), np.ones(26)
        self.rby = Stub()
        status = self.rby.RobotCommandFeedback.Status
        self.robot._stream = Stub()
        self.robot._stream.send_command.return_value = SimpleNamespace(valid=True, status=status.Running)
        self.action = {f"{side}_arm_{i}": 0.0 for side in ("right", "left") for i in range(7)}

    def test_config_must_be_joint_position_both_arms(self):
        from lerobot_robot_rby1.config_rby1 import Rby1Config

        with self.assertRaisesRegex(ValueError, "move_to_ready_on_connect"):
            check_config(Rby1Config())
        with self.assertRaisesRegex(ValueError, "use_impedance"):
            check_config(Rby1Config(move_to_ready_on_connect=False, use_impedance=True))
        check_config(Rby1Config(move_to_ready_on_connect=False))

    def test_hold_time_reaches_every_arm_command_and_is_acknowledged(self):
        with patch.object(hold_rby1.cb, "build_limb_command") as spy:
            HoldRby1._send_joint_action(self.robot, self.rby, self.action)
        self.assertEqual([c.kwargs["hold_time"] for c in spy.call_args_list], [1.0, 1.0])
        self.assertTrue(all(c.kwargs["use_impedance"] is False for c in spy.call_args_list))
        self.assertEqual(self.robot._stream.send_command.call_count, 1)
        for bad in (
            SimpleNamespace(valid=False, status=self.rby.RobotCommandFeedback.Status.Running),
            SimpleNamespace(valid=True, status=self.rby.RobotCommandFeedback.Status.Finished),
        ):
            self.robot._stream.send_command.return_value = bad
            with patch.object(hold_rby1.cb, "build_limb_command"), self.assertRaises(SystemFault):
                HoldRby1._send_joint_action(self.robot, self.rby, self.action)

    def test_cancel_ends_stream_and_control_and_reopens_on_next_command(self):
        stream, sdk = self.robot._stream, Stub()
        self.robot._robot = sdk
        sdk.cancel_control.return_value = True
        HoldRby1.cancel(self.robot)
        stream.cancel.assert_called_once()
        sdk.cancel_control.assert_called_once()
        self.assertIsNone(self.robot._stream)
        sdk.create_command_stream.return_value.send_command.return_value = SimpleNamespace(
            valid=True, status=self.rby.RobotCommandFeedback.Status.Initializing
        )
        with patch.object(hold_rby1.cb, "build_limb_command"):
            HoldRby1._send_joint_action(self.robot, self.rby, self.action)
        sdk.create_command_stream.assert_called_once_with(priority=1)
        sdk.cancel_control.return_value = False
        with self.assertRaises(SystemFault):
            HoldRby1.cancel(self.robot)
        self.assertFalse(sdk.disconnect.called)

    def test_configure_reads_the_filter_and_never_writes(self):
        sdk = Stub()
        self.robot._robot = sdk
        for value, ok in (("5", True), ("5.000000", True), ("10", False), ("", False)):
            sdk.get_parameter.return_value = value
            if ok:
                HoldRby1.configure(self.robot)
            else:
                with self.assertRaisesRegex(RuntimeError, "does not write"):
                    HoldRby1.configure(self.robot)
        sdk.get_parameter.assert_called_with(hold_rby1.CUTOFF)
        self.assertFalse(sdk.set_parameter.called)


class EnvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = ModelM()
        cls.dir = TemporaryDirectory()
        cls.safety = load_safety(write_safety(Path(cls.dir.name)))

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def make(self, commands=True, **kwargs):
        self.robot = mock_robot()
        self.operator = Operator(**QUIET)
        self.now, self.ticks, self.hook = [0.0], [0], None
        self.sent = []
        send = self.robot.send_action

        def record(action):
            self.sent.append(np.array([action[k] for k in sorted(action)]))
            return send(action)

        self.robot.send_action = record

        def sleep(dt):
            self.now[0] += max(dt, 1e-3)
            self.ticks[0] += 1
            if self.hook:
                self.hook(self.ticks[0])

        args = dict(mock=True, allow_real=False, commands=commands, grip_close=self.safety.rule.close)
        args.update(kwargs)
        return Rby1Env(self.robot, self.operator, clock=lambda: self.now[0], sleep=sleep, **args, **QUIET)

    def test_state_timestamp_must_advance_even_when_count_increases(self):
        for jump in (0, -1, float("nan"), float("inf")):
            env = self.make(commands=False)
            env.observe()
            sample, count = self.robot.resfit_latest()
            sample.state_time += jump
            with patch.object(self.robot, "resfit_latest", return_value=(sample, count + 1)):
                with self.assertRaisesRegex(SystemFault, "SDK state timestamp"):
                    env.observe()
            self.assertEqual(self.sent, [])

    def test_read_only_session(self):
        env = self.make(commands=False)
        obs = env.observe()
        self.assertEqual(obs.state.shape, (16,))
        np.testing.assert_allclose(obs.state[:14], obs.q[self.model.arms], atol=1e-6)
        self.now[0] += 0.01
        self.assertGreater(env.observe().timestamp, obs.timestamp)
        with self.assertRaises(Rejected):
            env.step(obs.state)
        env.stop()
        self.assertEqual((self.robot.cancels, self.sent), (0, []))
        self.assertFalse(env.allow_real)

    def test_step_and_cancel_stop(self):
        env = self.make()
        obs = env.observe()
        command = obs.state.copy()
        command[7] += 0.01
        final, after, outcome = env.step(command)
        np.testing.assert_allclose(final, command, atol=1e-6)
        self.assertAlmostEqual(after.state[7], command[7], places=5)
        self.assertEqual(outcome, "")
        env.stop()
        env.stop()
        self.assertEqual(self.robot.cancels, 1)

    def test_a_key_ends_the_attempt_before_the_next_send(self):
        for key, verdict in (("1", "success"), ("s", "F8"), ("q", "x")):
            env = self.make()
            obs = env.observe()
            env.step(obs.state)
            self.operator.on_key(key)
            with self.assertRaises(EndAttempt) as end:
                env.step(obs.state)
            self.assertEqual((end.exception.args[0], len(self.sent)), (verdict, 1))

    def test_real_commands_need_an_armed_watchdog(self):
        env = self.make(mock=False, allow_real=True)
        obs = env.observe()
        with self.assertRaisesRegex(Rejected, "watchdog"):
            env.step(obs.state)
        with self.assertRaisesRegex(Rejected, "watchdog"):
            env.arm()
        self.assertFalse(env.watchdog_active())
        self.assertEqual(self.sent, [])
        dog = FakeDog()
        env = self.make(mock=False, allow_real=True, watchdog=lambda: dog)
        env.arm()
        env.arm()
        self.assertEqual(dog.armed, 1)
        self.assertTrue(env.watchdog_active())
        obs = env.observe()
        env.step(obs.state)
        self.assertGreater(dog.beats, 1)
        self.operator.on_key("s")  # on_stop sets the watchdog interrupt at once
        self.assertTrue(dog.interrupt.is_set())
        with self.assertRaises(Rejected):
            env.watchdog_active()
        with self.assertRaises(EndAttempt):
            env.step(obs.state)
        self.assertEqual(len(self.sent), 1)
        env.disarm()
        self.assertEqual((dog.closed, env.watchdog), (1, None))

    def test_retreat_moves_back_along_port_z_in_slow_joint_steps(self):
        env = self.make()
        port = ready_port(self.robot, self.model)
        speed = self.safety.reset.max_joint_speed
        self.assertEqual(env.retreat(self.model, port, self.safety.limits, 0.01, speed), "")
        x = port.error(self.model.fk(env.observe().q))
        self.assertAlmostEqual(x[2], -0.01, delta=5e-4)
        self.assertLess(np.abs(x[:2]).max(), 5e-4)
        self.assertLess(np.abs(x[3:]).max(), 1e-3)
        steps = np.abs(np.diff(np.stack([s[:14] for s in self.sent]), axis=0))
        self.assertLessEqual(steps.max(), speed / 30 + 1e-6)
        self.assertEqual(self.robot.cancels, 1)
        sent = len(self.sent)
        self.assertEqual(env.retreat(self.model, port, self.safety.limits, 0.01, speed), "")
        self.assertEqual(len(self.sent), sent)

    def test_retreat_skips_far_hand_and_stops_on_s(self):
        env = self.make()
        port = ready_port(self.robot, self.model)
        far = Port(port.origin + port.axes[:, 0] * 0.5, port.axes, port.approach, port.depth)
        self.assertEqual(env.retreat(self.model, far, self.safety.limits, 0.01, 0.05), "")
        self.assertEqual(self.sent, [])
        self.hook = lambda n: n == 2 and self.operator.on_key("s")
        self.assertEqual(env.retreat(self.model, port, self.safety.limits, 0.01, 0.05), "operator stop")
        self.assertEqual((len(self.sent), self.robot.cancels), (2, 1))

    def test_ready_is_a_checked_slow_joint_move(self):
        env = self.make()
        ready = self.safety.reset.ready_q
        self.robot.set_pose(left=ready[7:] + 0.05)
        speed = self.safety.reset.max_joint_speed
        self.assertEqual(env.ready(self.model, self.safety.limits, ready, speed), "")
        np.testing.assert_allclose(env.observe().state[:14], ready, atol=1e-5)
        commands = np.stack([s[:14] for s in self.sent])
        self.assertGreaterEqual(len(commands), 0.05 / (speed / 30))
        self.assertLessEqual(np.abs(np.diff(commands, axis=0)).max(), speed / 30 + 1e-6)
        tight = load_safety(write_safety(Path(self.dir.name), **{"limits.current_a": {"right": [0.01] * 7,
                                                                                         "left": [0.01] * 7}}))
        self.robot.set_pose(left=ready[7:] + 0.05)
        sent = len(self.sent)
        self.assertEqual(env.ready(self.model, tight.limits, ready, speed), "torque/current")
        self.assertEqual(len(self.sent), sent)

    def test_teleop_takes_gripper_only_when_leader_matches(self):
        env = self.make()
        leader = mock_leader(grippers=(1.0, 1.0))  # left leader open, robot holds closed

        def hook(n):
            if n == 5:
                self.assertEqual(self.robot._mock_cmd["left_gripper_0"], 0.0)
                leader.action["left_gripper_0"] = 0.1
            if n == 10:
                self.operator.on_key("r")

        self.hook = hook
        self.assertEqual(env.teleop_until_start(leader, self.model, self.safety.limits), "start")
        self.assertEqual((leader.resets, self.robot.ramp_restarts, self.robot.cancels), (1, 1, 1))
        self.assertAlmostEqual(self.robot._mock_cmd["left_gripper_0"], 0.1)
        self.assertEqual(self.robot._mock_cmd["right_gripper_0"], 1.0)

    def test_teleop_stops_on_overload_or_a_jump(self):
        env = self.make()
        tight = load_safety(write_safety(Path(self.dir.name), **{"limits.current_a": {"right": [0.01] * 7,
                                                                                         "left": [0.01] * 7}}))
        self.assertEqual(env.teleop_until_start(mock_leader(), self.model, tight.limits), "stop")
        leader = mock_leader()
        leader.action["left_arm_3"] += 1.0
        self.assertEqual(env.teleop_until_start(leader, self.model, self.safety.limits), "stop")
        self.assertEqual(self.sent, [])


# ----- watchdog process (spawned; the fake robot reads and writes files) ---------


class _FakeRobot:
    def __init__(self, folder):
        self.folder = Path(folder)

    def get_state(self):
        load = json.loads((self.folder / "load.json").read_text())
        torque = np.zeros(26)
        torque[10:24] = load
        return SimpleNamespace(torque=torque, gravity=np.zeros(26), current=np.zeros(26))

    def cancel_control(self):
        with (self.folder / "cancels").open("a") as f:
            f.write("1\n")
        return True


@contextmanager
def fake_connect(address):
    yield _FakeRobot(address)


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.load(0.0)
        limits = load_safety(write_safety(self.folder)).limits
        self.dog = Watchdog(str(self.folder), limits, fake_connect)

    def load(self, value):
        # The child reads this file every 5 ms: replace it atomically.
        tmp = self.folder / "load.tmp"
        tmp.write_text(json.dumps([value] * 14))
        os.replace(tmp, self.folder / "load.json")

    def cancels(self):
        path = self.folder / "cancels"
        return len(path.read_text().split()) if path.exists() else 0

    def wait(self, condition, seconds=5.0):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end:
            time.sleep(0.01)
        return condition()

    def test_overload_cancels_control_in_the_child(self):
        self.dog.arm()
        self.dog.beat()
        self.load(50.0)
        self.assertTrue(self.wait(lambda: self.dog.status.value == -1))
        with self.assertRaises(Rejected) as caught:
            self.dog.require()
        self.assertNotIsInstance(caught.exception, SystemFault)
        self.dog.close()
        self.assertEqual(self.cancels(), 1)

    def test_operator_interrupt_and_missed_heartbeat(self):
        self.dog.arm()
        self.dog.interrupt.set()
        self.assertTrue(self.wait(lambda: self.cancels() == 1))
        with self.assertRaises(Rejected):
            self.dog.require()
        self.dog.close()
        dog = Watchdog(str(self.folder), self.dog.limits, fake_connect)
        dog.arm()
        self.assertTrue(self.wait(lambda: dog.status.value == -2))
        with self.assertRaises(SystemFault):
            dog.require()
        with self.assertRaises(SystemFault):
            dog.close()
        self.assertEqual(self.cancels(), 2)

    def test_normal_close_does_not_cancel(self):
        self.dog.arm()
        self.dog.beat()
        self.dog.close()
        self.assertEqual(self.cancels(), 0)


if __name__ == "__main__":
    sys.exit(unittest.main())
