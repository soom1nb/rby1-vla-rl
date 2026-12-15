"""e2e 10 flake: LeRobot's Robot.__del__ disconnects a robot collected while connected. The executor never does."""

import gc
import unittest
from unittest.mock import patch

from rby1_resfit.robot.mock_rby1 import MockHoldRby1, mock_robot


class GarbageCollection(unittest.TestCase):
    def test_a_dropped_executor_robot_is_never_disconnected(self):
        calls = []
        with patch.object(MockHoldRby1, "disconnect", lambda self: calls.append(1)):
            robot = mock_robot()
            self.assertTrue(robot.is_connected)
            del robot
            gc.collect()
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
