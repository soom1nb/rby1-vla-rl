"""Mock π0.5 server process (official openpi server class) against the executor's client."""

import os
import socket
import subprocess
import time
import unittest
from pathlib import Path

import numpy as np

from rby1_resfit.executor.pi05_client import Pi05
from rby1_resfit.tools.mock_pi05_server import fake_chunk

REPO = Path(__file__).resolve().parents[2]
OPENPI_PYTHON = REPO / "rby1-openpi/.venv/bin/python"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(OPENPI_PYTHON.is_file(), "openpi environment (rby1-openpi/.venv) is not installed")
class MockServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.proc = subprocess.Popen(
            [str(OPENPI_PYTHON), str(REPO / "rby1_resfit/tools/mock_pi05_server.py"), "--port", str(cls.port),
             "--checkpoint-id", "mock-only"],
            cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},  # openpi pins its own LeRobot
        )
        deadline = time.monotonic() + 120
        while True:
            try:
                Pi05(port=cls.port, timeout_ms=1000, checkpoint_id="mock-only").ping()
                break
            except (TimeoutError, ConnectionError):
                if cls.proc.poll() is not None or time.monotonic() > deadline:
                    cls.proc.kill()
                    raise RuntimeError(cls.proc.stderr.read().decode()[-2000:])

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()
        cls.proc.stderr.close()

    def images(self):
        return {
            "front": np.zeros((480, 640, 3), np.uint8),
            "left": np.zeros((640, 480, 3), np.uint8),
            "right": np.zeros((3, 64, 48), np.float32),
        }

    def test_reply_matches_real_format(self):
        state = np.linspace(-1, 1, 16).astype(np.float32)
        actions = Pi05(port=self.port, checkpoint_id="mock-only")(state, self.images(), "insert")
        self.assertEqual((actions.shape, actions.dtype), ((40, 16), np.float32))
        np.testing.assert_array_equal(actions, fake_chunk(state))
        np.testing.assert_array_equal(actions[:, 14:], np.tile(state[14:], (40, 1)))

    def test_raw_reply_has_timing_and_checkpoint(self):
        client = Pi05(port=self.port, checkpoint_id="mock-only")
        obs = {"observation/state": np.zeros(16, np.float32), "prompt": "insert"}
        obs.update({f"observation/{k}_image": v for k, v in self.images().items()})
        reply = client._request({"endpoint": "get_action", "data": {"observation": obs, "checkpoint_id": "mock-only"}})
        self.assertEqual(set(reply), {"actions", "policy_timing", "checkpoint_id"})
        self.assertGreaterEqual(reply["policy_timing"]["infer_ms"], 0)

    def test_bad_requests_are_errors(self):
        with self.assertRaises(RuntimeError):
            Pi05(port=self.port, checkpoint_id="other")(np.zeros(16, np.float32), self.images(), "insert")
        with self.assertRaises(ConnectionError):
            Pi05(port=self.port, checkpoint_id="other").ping()
        client = Pi05(port=self.port)
        reply = client._request({"endpoint": "get_action", "data": {"observation": {
            "observation/state": np.zeros(16, np.float32), "prompt": "insert"}}})
        self.assertIn("error", reply)
        with self.assertRaises(RuntimeError):
            client(np.zeros(15, np.float32), self.images(), "insert")


if __name__ == "__main__":
    unittest.main()
