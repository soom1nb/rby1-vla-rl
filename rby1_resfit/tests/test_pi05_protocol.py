"""Run the supplied OpenPI server dispatch with a fake policy and memory-only socket."""

import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch

import msgpack
import numpy as np

from rby1_resfit.executor.pi05_client import Pi05, _decode, _encode


class ProtocolTest(TestCase):
    def test_dispatch_with_checkpoint_and_mixed_cameras(self):
        file = Path(__file__).resolve().parents[2] / "rby1-openpi/src/openpi/serving/zmq_policy_server.py"
        spec = spec_from_file_location("test_policy_server", file)
        mod = module_from_spec(spec)
        # Avoid loading JAX/weights. The actual MsgSerializer and server dispatch execute below.
        with patch.dict(
            sys.modules,
            {name: MagicMock() for name in ("openpi", "openpi.training", "openpi.policies", "tyro")},
        ):
            spec.loader.exec_module(mod)
        server = object.__new__(mod.Pi05ZMQPolicyServer)
        server.ctx, server.sock, server.policy = MagicMock(), MagicMock(), MagicMock()
        server.address, server.checkpoint_id = "in-memory", "connector/run/50"
        expected = np.arange(640, dtype=np.float32).reshape(40, 16)
        server.policy.infer.return_value = {"actions": expected}

        def request(payload):
            packet = msgpack.packb(payload, default=_encode, use_bin_type=True)
            server.sock.recv.side_effect = [packet, KeyboardInterrupt()]
            server.run()
            return msgpack.unpackb(server.sock.send.call_args.args[0], object_hook=_decode, raw=False)

        images = {
            "front": np.ones((3, 48, 64), np.float32),
            "left": np.zeros((3, 64, 48), np.float32),
            "right": np.zeros((3, 64, 48), np.float32),
        }
        client = Pi05(checkpoint_id=server.checkpoint_id)
        with patch.object(Pi05, "_request", side_effect=request):
            client.ping()
            actual = client(np.zeros(16, np.float32), images, "insert")
            np.testing.assert_array_equal(actual, expected)
            sent = server.policy.infer.call_args.args[0]
            self.assertEqual(sent["observation/front_image"].shape, (48, 64, 3))
            self.assertEqual(sent["observation/left_image"].shape, (64, 48, 3))
            server.checkpoint_id = "connector/run/51"
            with self.assertRaises(RuntimeError):
                client(np.zeros(16, np.float32), images, "insert")
            server.policy.infer.assert_called_once()
