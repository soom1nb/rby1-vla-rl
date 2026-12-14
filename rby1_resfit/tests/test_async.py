"""Exercise the actual patched client with injected devices and inference."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "rby1-lerobot/lerobot-async-rby1"))
sys.path.insert(0, str(ROOT / "rby1-lerobot/lerobot-robot-rby1"))
from lerobot_robot_rby1.rby1 import Rby1, Rby1Config

from rby1_resfit.executor.pi05_client import JOINTS

with patch("lerobot_async_inference.helpers.get_logger", return_value=MagicMock()):
    from lerobot_async_inference import robot_client as client


class AsyncTests(unittest.TestCase):
    def setUp(self):
        self.robot = MagicMock()
        self.robot.action_features = dict.fromkeys(JOINTS, float)
        self.robot.observation_features = {**self.robot.action_features, "front": (), "left": (), "right": ()}
        self.cfg = client.RobotClientConfig(robot=Rby1Config(), actions_per_chunk=40, backend="pi05_zmq")
        self.remote = MagicMock()
        for ctx in (
            patch.object(client, "make_robot_from_config", return_value=self.robot),
            patch.dict(client.REMOTE_ZMQ_BACKENDS["pi05_zmq"], {"client_cls": lambda **kw: self.remote}),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_no_device_contact_for_missing_camera_or_bad_handshake(self):
        self.remote.ping.return_value = False
        with self.assertRaises(ConnectionError):
            client.async_client.__wrapped__(self.cfg)
        self.remote.close.assert_called_once()
        self.robot.connect.assert_not_called()
        del self.robot.observation_features["left"]
        with self.assertRaises(ValueError):
            client.RobotClient(self.cfg)
        self.robot.connect.assert_not_called()

    def test_cleanup_interrupted_start(self):
        order = []
        self.remote.ping.side_effect = lambda: order.append("ping") or True

        def interrupted():
            order.append("connect")
            raise RuntimeError("simulated startup error")

        self.robot.connect.side_effect = interrupted
        with self.assertRaisesRegex(RuntimeError, "simulated startup error"):
            client.async_client.__wrapped__(self.cfg)
        self.assertEqual(order, ["ping", "connect"])
        self.robot.disconnect.assert_called_once()
        self.remote.close.assert_called_once()

    def test_bad_remote_result_and_next_timestep(self):
        obj = client.RobotClient(self.cfg)
        obj.latest_action = 39
        self.robot.get_observation.return_value = {**dict.fromkeys(JOINTS, 0.0), "left": None}
        with (
            patch.object(obj, "_build_remote_observation", return_value={}),
            patch("builtins.open", MagicMock()),
        ):
            obj.control_loop_remote_observation("task")
        obs, _ = obj.remote_observation_queue.get_nowait()
        self.assertEqual(obs.get_timestep(), 40)
        for response in (torch.full((2, 16), float("nan")), torch.empty((0, 16))):
            with self.assertRaises(ValueError):
                obj._convert_remote_actions({"actions": response.numpy()}, obs)

    def test_guard_protects_existing_only(self):
        obj = client.RobotClient(self.cfg)

        def actions(offset=0):
            return [
                client.TimedAction(timestamp=float(i), timestep=i, action=torch.tensor(i + offset))
                for i in range(40)
            ]

        obj._aggregate_action_queues(actions())
        self.assertEqual([a.get_timestep() for a in obj.action_queue.queue], list(range(40)))
        obj._aggregate_action_queues(actions(100))
        self.assertEqual([a.get_action().item() for a in obj.action_queue.queue][:6], [0, 1, 2, 3, 4, 105])
        obj.action_queue.queue.clear()
        obj.latest_action = 9
        obj._aggregate_action_queues(actions(10)[10:12])
        obj._aggregate_action_queues(actions(100))
        self.assertEqual([a.get_action().item() for a in obj.action_queue.queue][:4], [20, 21, 112, 113])

    def test_plugin_reports_clipped_target_and_partial_cleanup(self):
        robot = object.__new__(Rby1)
        robot._config = self.cfg.robot
        robot._is_connected = True
        robot._send_joint_action = MagicMock()
        robot._send_gripper_action = MagicMock()
        requested = dict.fromkeys(JOINTS, 10.0)
        applied = robot.send_action(requested)
        self.assertNotEqual(applied["left_arm_1"], 10.0)
        self.assertEqual(applied["right_gripper_0"], 1.0)
        self.assertEqual(requested["right_gripper_0"], 10.0)
        self.assertEqual(robot._send_joint_action.call_args.args[1], applied)
        robot._is_connected = False
        cam, sdk = MagicMock(), MagicMock()
        robot.cameras = {"front": cam}
        robot._robot, robot._stream, robot._gripper = sdk, None, None
        robot._connect_devices = MagicMock(side_effect=RuntimeError("init"))
        with self.assertRaises(RuntimeError):
            robot.connect()
        cam.disconnect.assert_called_once()
        sdk.disconnect.assert_called_once()
