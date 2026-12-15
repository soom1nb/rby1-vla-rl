"""E-08 gripper threshold, G-03 camera capture time, G-04 send/cancel race, M3-01 escape sequences."""

import time
import unittest
from types import SimpleNamespace

import numpy as np

from rby1_resfit.data.key_listener import escape
from rby1_resfit.executor.rby1_env import CAMERAS, Rby1Env
from rby1_resfit.safety.checks import Rejected, SystemFault


def bare(**attrs):
    env = object.__new__(Rby1Env)
    env.__dict__.update(attrs)
    return env


class GripThreshold(unittest.TestCase):
    def test_threshold_is_gate_close(self):
        state = np.r_[np.zeros(14), 0.2, 0.8]
        np.testing.assert_array_equal(bare(_grip=None, grip_close=0.3).grip_target(state), [0.0, 1.0])
        np.testing.assert_array_equal(bare(_grip=None, grip_close=0.1).grip_target(state), [1.0, 1.0])

    def test_missing_threshold_refuses(self):
        with self.assertRaises(SystemFault):
            bare(_grip=None, grip_close=None).grip_target(np.zeros(16))


class CameraTime(unittest.TestCase):
    def env(self, stamps):
        self.raw = {name: object() for name in CAMERAS}
        cameras = {name: SimpleNamespace(last_color_read=(self.raw[name], t), latest_timestamp=time.perf_counter())
                   for name, t in zip(CAMERAS, stamps, strict=False)}
        return bare(robot=SimpleNamespace(cameras=cameras), clock=lambda: 100.0)

    def test_oldest_frame_in_executor_clock(self):
        now = time.perf_counter()
        got = self.env([now - 0.01, now - 0.05, now - 0.02])._camera_time(self.raw)
        self.assertAlmostEqual(got, 100.0 - 0.05, delta=0.02)

    def test_missing_stamp_refuses(self):
        now = time.perf_counter()
        for stamps in ([now, now, None], [now, now], [now, now, float("nan")]):
            with self.subTest(stamps=stamps), self.assertRaises(SystemFault):
                self.env(stamps)._camera_time(self.raw)

    def test_mismatched_frame_refuses(self):
        env = self.env([time.perf_counter()] * 3)
        self.raw["front"] = object()
        with self.assertRaises(SystemFault):
            env._camera_time(self.raw)


class _Dog:
    def __init__(self, stop_after_send):
        self.calls, self.stop_after_send = 0, stop_after_send

    def require(self):
        self.calls += 1
        if self.calls > 1 and self.stop_after_send:
            raise Rejected("Operator stop or joint load limit exceeded")


class _Robot:
    def send_action(self, action):
        raise SystemFault("stream closed by cancel_control")


class SendRace(unittest.TestCase):
    def send(self, dog):
        env = bare(commands=True, is_mock=True, allow_real=False, watchdog=dog, robot=_Robot(), _moving=False,
                   operator=SimpleNamespace(stopped=False, quit=False))
        env._send(np.zeros(16))

    def test_send_failed_by_a_watchdog_stop_is_f8(self):
        with self.assertRaises(Rejected) as caught:
            self.send(_Dog(stop_after_send=True))
        self.assertNotIsInstance(caught.exception, SystemFault)

    def test_send_failure_without_a_stop_stays_a_fault(self):
        with self.assertRaises(SystemFault):
            self.send(_Dog(stop_after_send=False))


class EscapeSequences(unittest.TestCase):
    @staticmethod
    def keys(text):
        pending, out = "", []
        for ch in text:
            pending, key = escape(pending, ch)
            if key is not None:
                out.append(key)
        return out

    def test_function_and_arrow_keys_send_nothing(self):
        for seq in ("\x1b[15~", "\x1b[1;5A", "\x1bOP", "\x1b[A", "\x1b[11~", "\x1b\x1b[B"):
            with self.subTest(seq=repr(seq)):
                self.assertEqual(self.keys(seq), [])

    def test_plain_keys_and_alt_keys_pass(self):
        self.assertEqual(self.keys("1\x1b[15~0s"), ["1", "0", "s"])
        self.assertEqual(self.keys("\x1bs"), ["s"])  # a stop is never lost after a stray ESC


if __name__ == "__main__":
    unittest.main()
