"""Recheck 2 items judged not defects: S-01 null full_task, S-02 disarm, S-03 teleop step cap, S-05 stop order."""

import contextlib
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.safety import checks
from rby1_resfit.safety.checks import SystemFault
from rby1_resfit.safety.config import load_safety
from rby1_resfit.safety.watchdog import Watchdog, _monitor
from rby1_resfit.tests.test_safety_config import write_safety


class S01NullFullTask(unittest.TestCase):
    def test_all_null_full_task_loads_as_none(self):
        empty = dict.fromkeys(("left_min_m", "left_max_m", "right_min_m", "right_max_m", "max_steps"))
        with TemporaryDirectory() as d:
            self.assertIsNone(load_safety(write_safety(Path(d), full_task=empty)).full_task)


class S02Disarm(unittest.TestCase):
    def test_a_failed_close_still_clears_the_watchdog(self):
        class Broken:
            def close(self):
                raise SystemFault("Watchdog connection, heartbeat or stop failed")

        env = object.__new__(Rby1Env)
        env.watchdog = Broken()
        with self.assertRaises(SystemFault):
            env.disarm()
        self.assertIsNone(env.watchdog)


class S03TeleopStepCap(unittest.TestCase):
    def test_step_is_capped_by_limits_step(self):
        limits = SimpleNamespace(max_age=0.5, step=np.full(14, 0.01))
        with patch.object(checks, "_joints") as joints:
            checks.check_reset(None, None, None, None, limits, age=0.0, step=np.full(14, 10.0))
        np.testing.assert_array_equal(joints.call_args.args[-1], np.full(14, 0.01))


class _Robot:
    def __init__(self, status, torque, cancel=True):
        self.status, self.torque, self.seen, self.cancel = status, torque, [], cancel

    def get_state(self):
        return SimpleNamespace(torque=np.full(26, self.torque), gravity=np.zeros(26), current=np.zeros(26))

    def cancel_control(self):
        self.seen.append(self.status.value)
        if isinstance(self.cancel, Exception):
            raise self.cancel
        return self.cancel


class S05StopOrder(unittest.TestCase):
    def run_monitor(self, *, torque=0.0, interrupt=False, cancel=True):
        status = SimpleNamespace(value=0)
        robot = _Robot(status, torque, cancel)
        limits = SimpleNamespace(max_pause=5.0, torque=np.full(14, 1.0), current=np.full(14, 1.0))
        stop = threading.Event()
        if interrupt:
            stop.set()
        parent = SimpleNamespace(is_alive=lambda: True)
        with patch("rby1_resfit.safety.watchdog.mp.parent_process", return_value=parent):
            _monitor("unused", limits, lambda _: contextlib.nullcontext(robot), SimpleNamespace(value=0.0),
                     SimpleNamespace(value=0.0), status, threading.Event(), stop)
        return status.value, robot.seen

    def test_status_is_set_before_cancel_control(self):
        self.assertEqual(self.run_monitor(torque=5.0), (-1, [-1]))  # load limit
        self.assertEqual(self.run_monitor(interrupt=True), (2, [2]))  # operator stop

    def test_unconfirmed_cancel_is_a_failure(self):  # T-01
        self.assertEqual(self.run_monitor(torque=5.0, cancel=False), (-3, [-1]))
        status = SimpleNamespace(value=0)
        robot = _Robot(status, 5.0, ConnectionError("grpc"))
        limits = SimpleNamespace(max_pause=5.0, torque=np.full(14, 1.0), current=np.full(14, 1.0))
        with (patch("rby1_resfit.safety.watchdog.mp.parent_process", return_value=SimpleNamespace(is_alive=lambda: True)),
              self.assertRaises(ConnectionError)):
            _monitor("unused", limits, lambda _: contextlib.nullcontext(robot), SimpleNamespace(value=0.0),
                     SimpleNamespace(value=0.0), status, threading.Event(), threading.Event())
        self.assertEqual(status.value, -3)
        with self.assertRaises(SystemFault):
            dog = object.__new__(Watchdog)
            dog.status, dog.interrupt = status, threading.Event()
            dog.require()


if __name__ == "__main__":
    unittest.main()
