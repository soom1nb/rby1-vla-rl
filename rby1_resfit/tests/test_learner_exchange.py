"""Learner service, actor exchange and retention. No GPU, SSH or robot."""

import contextlib
import io
import json
import subprocess
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock as Stub
from unittest.mock import patch

import numpy as np
import torch
import yaml

from rby1_resfit.executor.exchange import Exchange
from rby1_resfit.rl import retention
from rby1_resfit.rl.learner import Learner
from rby1_resfit.rl.learner_service import Service, require_cuda
from rby1_resfit.rl.train import PREFIX
from rby1_resfit.tests.test_rl import make_episode

QUIET = {"say": lambda _: None, "retry": 0.0}


def trial(i: int, name: str):
    return replace(make_episode(start=i), source="mock", episode_id=name, chunk_idx=np.arange(5) // PREFIX,
                   dx_res=np.zeros((5, 3), np.float32))


def make_demos(root: Path) -> tuple[Path, Path]:
    demos = root / "demos"
    demos.mkdir()
    items = []
    for i in range(2):
        ep = replace(trial(i, f"demo_{i:06d}"), dx_res=None)
        ep.save(demos / f"{ep.episode_id}.npz")
        items.append({"id": ep.episode_id, "transitions": len(ep)})
    (demos / "manifest.json").write_text(json.dumps({
        "prefix": PREFIX, "episodes": items, "task": "insert", "checkpoint_id": "pi-05",
        "calibration_id": "bench-a", "alignment_rule": {"close": 0.3}, "rotation_axes": []}))
    config = root / "rl.yaml"
    config.write_text(yaml.safe_dump({
        "learner": {"hidden_dim": 32, "embed_dim": 16, "ensemble_size": 2},
        "training": {"batch_size": 4, "capacity": 200, "learning_starts": 5, "critic_warmup": 2, "utd": 1}}))
    return demos, config


class ServiceExchangeTests(unittest.TestCase):
    """feature/resfit-live-evaluation 6632c14 test_service_exchange_restart_and_identity, on synthetic episodes."""

    def setUp(self):
        torch.set_num_threads(1)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.demos, self.config = make_demos(self.root)
        self.online = self.root / "online"
        self.online.mkdir()

    def start(self, folder):
        return Service(folder, self.demos, device="cpu", config=self.config, synthetic=True)

    def test_restart_identity_lag_and_history(self):
        remote = self.root / "learner"
        service = self.start(remote)
        anchor = torch.load(remote / "ckpt/ep000000.pt", weights_only=True, map_location="cpu")
        ex = Exchange(str(remote), self.root / "cache")
        data, path = ex.receive(self.online, anchor, **QUIET)
        self.assertEqual(data["episodes"], 0)
        path.write_bytes(b"broken cache")
        self.assertEqual(ex.receive(self.online, anchor, **QUIET)[0]["episodes"], 0)
        other = self.start(self.root / "other")
        alt = Exchange(str(other.run), ex.cache)
        with self.assertRaisesRegex(ValueError, "changed"):
            alt.receive(self.online, anchor, **QUIET)
        agent = Learner.from_actor_state(data["learner"])
        self.assertFalse(hasattr(agent, "critics"))
        trial(10, "000001").save(self.online / "000001.npz")
        self.assertEqual(ex.receive(self.online, anchor, **QUIET)[0]["episodes"], 0)  # one behind is allowed
        with self.assertRaises(TimeoutError):
            ex.receive(self.online, anchor, max_lag=0, timeout=0, **QUIET)
        self.assertEqual(service.poll()[0]["episodes"], 1)
        self.assertEqual(self.start(remote).done, 1)
        self.assertEqual(ex.receive(self.online, anchor, **QUIET)[0]["episodes"], 1)
        with self.assertRaisesRegex(ValueError, "history"):
            ex.receive(self.root / "empty", anchor, **QUIET)
        (self.online / "000001.npz").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "history"):
            ex.receive(self.online, anchor, **QUIET)

    def test_scores_are_rebuilt_per_learner_run(self):
        remote = self.root / "learner"
        service, other = self.start(remote), self.start(self.root / "other")
        ex = Exchange(str(remote), self.root / "cache")
        with (self.root / "cycle_log.jsonl").open("w") as log:
            for run_id, stage, full, mock, result in ((service.run_id, "eval", False, False, "1"),
                                                      (other.run_id, "eval", False, False, "1"),
                                                      (service.run_id, "base_only", False, False, "1"),
                                                      (service.run_id, "eval", True, False, "1"),
                                                      (service.run_id, "eval", False, True, "1"),
                                                      (service.run_id, "eval", False, False, "x")):
                log.write(json.dumps({"learner_id": run_id, "stage": stage, "full_task": full, "result": result,
                                      "mock": mock, "snapshot": "ep000000.pt"}) + "\n")
        for _ in range(2):
            ex.publish_scores(self.root, service.run_id)
        scores = remote / "eval_scores.json"
        self.assertEqual(json.loads(scores.read_text()), {"ep000000.pt": {"success": 1, "valid": 1,
                                                                          "run_id": service.run_id}})
        self.assertEqual(retention.best_evaluated(scores, run_id=service.run_id), 0)
        self.assertIsNone(retention.best_evaluated(scores, run_id=other.run_id))

    def test_slow_learner_and_copy_failures_wait_instead_of_ending(self):
        remote = self.root / "learner"
        service = self.start(remote)
        anchor = torch.load(remote / "ckpt/ep000000.pt", weights_only=True, map_location="cpu")
        ex = Exchange(str(remote), self.root / "cache")
        for i in (1, 2):
            trial(10 * i, f"{i:06d}").save(self.online / f"{i:06d}.npz")
        polls = {"n": 0}

        def abort():
            polls["n"] += 1
            if polls["n"] == 3:
                service.poll()  # the learner catches up while the executor waits
            return polls["n"] > 50

        with patch("rby1_resfit.executor.exchange.time.sleep"):
            data, _ = ex.receive(self.online, anchor, abort=abort, **QUIET)
        self.assertGreaterEqual(data["episodes"], 1)
        self.assertLess(polls["n"], 50)
        real_latest, failures = ex.latest, {"n": 0}

        def flaky():
            failures["n"] += 1
            if failures["n"] <= 2:
                raise subprocess.CalledProcessError(23, ["rsync"])
            return real_latest()

        ex.latest = flaky
        with patch("rby1_resfit.executor.exchange.time.sleep"):
            self.assertIsNotNone(ex.receive(self.online, anchor, **QUIET))
        self.assertEqual(failures["n"], 3)
        ex.latest = Stub(side_effect=OSError("network down"))
        with patch("rby1_resfit.executor.exchange.time.sleep"):
            self.assertIsNone(ex.receive(self.online, anchor, abort=iter([False] * 5 + [True]).__next__, **QUIET))


class ExchangeTests(unittest.TestCase):
    """review-fixes a6cdec3 ExchangeTests, adapted to the run-bound snapshot format."""

    def test_local_folder_sync_and_push(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            ex = Exchange(str(d / "learner"), d / "cache")
            self.assertFalse(ex.ssh)
            online = d / "online"
            online.mkdir()
            for name in ("000001.npz", "000002.npz"):
                (online / name).write_bytes(name.encode())
            (d / "learner/online").mkdir(parents=True)
            (d / "learner/online/000001.npz").write_bytes(b"000001.npz")
            ex.sync(online, "online")
            self.assertEqual((d / "learner/online/000002.npz").read_bytes(), b"000002.npz")
            (d / "learner/online/000001.npz").write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                ex.sync(online, "online")
            ex.push(online / "000001.npz", "other")
            self.assertTrue((d / "learner/other/000001.npz").is_file())

    def test_rsync_commands(self):
        with TemporaryDirectory() as d:
            run = Stub()
            ex = Exchange("user@side:/runs/r1", Path(d), run=run)
            self.assertTrue(ex.ssh)
            ex.push(Path("/a/000003.npz"), "online")
            ex.sync(Path("/a"), "online")
            push, sync = (c.args[0] for c in run.call_args_list)
            self.assertEqual(push[-2:], ["/a/000003.npz", "user@side:/runs/r1/online/"])
            self.assertIn("--ignore-existing", sync)
            self.assertEqual(sync[-3:], ["--", "/a/", "user@side:/runs/r1/online/"])
            with self.assertRaises(ValueError):
                Exchange("user@side:runs; rm -rf /", Path(d), run=run)


class RetentionTests(unittest.TestCase):
    def test_keep_and_prune(self):
        self.assertEqual(retention.keep(range(60), best=13), {0, 13, 25, 50, 57, 58, 59})
        self.assertEqual(retention.keep(range(31), best=2), {0, 2, 25, 28, 29, 30})
        self.assertEqual(retention.keep([3, 4], latest=3, every=25), {3, 4})
        with TemporaryDirectory() as d:
            d = Path(d)
            for n in range(30):
                (d / f"ep{n:06d}.pt").write_bytes(b"")
            (d / "latest.json").write_text("{}")
            (d / "scores.json").write_text(json.dumps({
                "ep000005.pt": {"success": 2, "valid": 4, "run_id": "a"},
                "ep000010.pt": {"success": 2, "valid": 4, "run_id": "a"},
                "ep000020.pt": {"success": 3, "valid": 3, "run_id": "b"},
                "ep000021.pt": {"success": 5, "valid": 3, "run_id": "a"},
                "init.pt": {"success": 9, "valid": 9, "run_id": "a"},
            }))
            best = retention.best_evaluated(d / "scores.json", run_id="a")
            self.assertEqual(best, 10)  # ties go to the later snapshot; other runs, bad rows, unnumbered ignored
            retention.prune(d, best=best, protect=(7,))
            left = sorted(p.name for p in d.iterdir())
            self.assertEqual(left, ["ep000000.pt", "ep000007.pt", "ep000010.pt", "ep000025.pt", "ep000027.pt",
                                    "ep000028.pt", "ep000029.pt", "latest.json", "scores.json"])


class CudaTests(unittest.TestCase):
    def test_learner_refuses_without_cuda(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            require_cuda("cpu")
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("CUDA", err.getvalue())
        with patch.object(torch.cuda, "is_available", return_value=False), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit):
                require_cuda("cuda")


if __name__ == "__main__":
    unittest.main()
