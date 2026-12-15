"""The stage key without git: a deployed stamp, verified against the files (ADR-045)."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rby1_resfit.executor import robot_run
from rby1_resfit.tools import deploy_stamp


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          capture_output=True, text=True, check=True).stdout


class DeployStampTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        (self.repo / "rby1_resfit/executor").mkdir(parents=True)
        (self.repo / "rby1_resfit/executor/a.py").write_text("x = 1\n")
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "c")
        self.commit = git(self.repo, "rev-parse", "HEAD").strip()

    def tearDown(self):
        self.tmp.cleanup()

    def test_stamp_gives_the_commit_until_code_changes(self):
        self.assertEqual(deploy_stamp.stamped_version(self.repo), "unknown")
        deploy_stamp.write(self.repo)
        self.assertEqual(deploy_stamp.stamped_version(self.repo), self.commit)
        (self.repo / "rby1_resfit/executor/__pycache__").mkdir()
        (self.repo / "rby1_resfit/executor/__pycache__/a.py").write_text("")
        self.assertEqual(deploy_stamp.stamped_version(self.repo), self.commit)
        (self.repo / "rby1_resfit/executor/b.py").write_text("")
        added = deploy_stamp.stamped_version(self.repo)
        self.assertTrue(added.startswith(self.commit + "+"))
        (self.repo / "rby1_resfit/executor/b.py").unlink()
        (self.repo / "rby1_resfit/executor/a.py").write_text("x = 2\n")
        edited = deploy_stamp.stamped_version(self.repo)
        self.assertTrue(edited.startswith(self.commit + "+"))
        self.assertNotEqual(edited, added)

    def test_stamp_refuses_uncommitted_code(self):
        (self.repo / "rby1_resfit/executor/a.py").write_text("x = 3\n")
        with self.assertRaises(SystemExit):
            deploy_stamp.write(self.repo)
        self.assertFalse((self.repo / "deploy_stamp.json").exists())

    def test_code_version_uses_the_stamp_without_git(self):
        deploy_stamp.write(self.repo)
        with patch.object(robot_run, "REPO", self.repo), \
                patch.object(robot_run.subprocess, "run", side_effect=FileNotFoundError("git")):
            self.assertEqual(robot_run.code_version(), self.commit)
            (self.repo / "deploy_stamp.json").unlink()
            self.assertEqual(robot_run.code_version(), "unknown")


if __name__ == "__main__":
    unittest.main()
