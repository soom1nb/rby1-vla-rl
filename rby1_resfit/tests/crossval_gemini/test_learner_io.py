"""C2-01/G-10/M1-01/MB-05 exchange waits and ssh; C2-03 leftover intermediate checkpoints."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rby1_resfit.executor.exchange import Exchange
from rby1_resfit.rl.train import train


class LearnerIO(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_receive_timeout_holds_while_the_snapshot_copy_fails(self):
        ex = Exchange(str(self.root / "learner"), self.root / "cache")
        with patch.object(Exchange, "latest", side_effect=OSError("unreachable")):
            with self.assertRaisesRegex(TimeoutError, "snapshot"):
                ex.receive(self.root / "online", {}, timeout=0, retry=0.0, say=lambda _: None)

    def test_rsync_ssh_does_not_prompt_or_hang_on_connect(self):
        calls = []
        ex = Exchange("user@host:/abs/run", self.root / "cache", run=lambda args, **_: calls.append(args))
        ex.push(self.root / "file.json")
        self.assertIn("--rsh=ssh -o BatchMode=yes -o ConnectTimeout=10", calls[0])

    def test_train_refuses_leftover_intermediate_checkpoints(self):
        (self.root / "out.ep000010.pt").write_bytes(b"old")
        with self.assertRaisesRegex(FileExistsError, "ep000010"):
            train(self.root / "demos", self.root / "online", self.root / "out.pt")


if __name__ == "__main__":
    unittest.main()
