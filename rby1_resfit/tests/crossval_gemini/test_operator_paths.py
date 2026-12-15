"""R-02 stop/disarm never raise, F2-13 dry watchdog verdict, F2-06 shared reasons, M2-02/MB-01 pre-connect order."""

import inspect
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from rby1_resfit.executor import episode_runner, robot_run
from rby1_resfit.safety import checks
from rby1_resfit.safety.checks import SystemFault
from rby1_resfit.safety.config import load_safety
from rby1_resfit.tests.test_safety_config import write_safety


class _Env:
    def __init__(self, fail):
        self.fail = fail

    def stop(self):
        if self.fail:
            raise SystemFault("cancel_control failed")

    def disarm(self):
        if self.fail:
            raise SystemFault("Watchdog connection, heartbeat or stop failed")


class HaltDisarm(unittest.TestCase):
    def test_failures_are_reported_not_raised(self):
        said = []
        ctx = SimpleNamespace(env=_Env(True), say=said.append)
        self.assertIn("stop failed", robot_run._halt(ctx))
        self.assertIn("watchdog", robot_run._disarm(ctx))
        self.assertEqual(len(said), 2)

    def test_success_returns_none(self):
        ctx = SimpleNamespace(env=_Env(False), say=lambda _: None)
        self.assertIsNone(robot_run._halt(ctx))
        self.assertIsNone(robot_run._disarm(ctx))


class DryVerdict(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.safety = load_safety(write_safety(Path(tmp.name)))

    def record(self, **change):
        base = {"frames": round(self.safety.stages.dry_seconds * 30), "blocking_events": {}, "stop_key_checked": True,
                "watchdog_stop": True, "age_p99_s": 0.01, "pause_max_s": 0.1}
        return {**base, **change}

    def test_unconfirmed_watchdog_stop_fails_dry(self):
        self.assertTrue(robot_run.healthy("dry", [self.record()], self.safety))
        self.assertTrue(robot_run.healthy("dry", [self.record(watchdog_stop=None)], self.safety))  # mock
        self.assertFalse(robot_run.healthy("dry", [self.record(watchdog_stop=False)], self.safety))


class SharedReasons(unittest.TestCase):
    def test_blocking_reasons_are_the_raised_constants(self):
        self.assertEqual(robot_run.DRY_BLOCKING, (checks.TORQUE_CURRENT,))
        self.assertIs(robot_run.ZERO_CHECK, episode_runner.ZERO_CHECK)
        self.assertIn("Rejected(TORQUE_CURRENT)", inspect.getsource(checks))
        self.assertIn("Rejected)(ZERO_CHECK)", inspect.getsource(episode_runner))


class PreConnectOrder(unittest.TestCase):
    def test_actor_check_and_empty_gripper_question_come_before_connect(self):
        source = inspect.getsource(robot_run.build)
        connect = source.index("robot.connect()")
        self.assertLess(source.index("_check_actor(path"), connect)
        self.assertLess(source.index("양손 그리퍼가 비어 있는가"), connect)
        self.assertLess(source.index("below_floor()"), connect)


if __name__ == "__main__":
    unittest.main()
