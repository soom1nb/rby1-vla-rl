"""Bring-up and exchange regressions. No hardware, GPU, SSH or policy server."""

import json
import unittest
from contextlib import nullcontext
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock as Stub
from unittest.mock import patch

import numpy as np
import torch
import yaml

from rby1_resfit.executor import loop
from rby1_resfit.executor.episode_runner import EndAttempt, collect
from rby1_resfit.executor.exchange import Exchange
from rby1_resfit.executor.operator_keys import Operator
from rby1_resfit.executor.run import Mock
from rby1_resfit.executor.stages import StageLog, healthy
from rby1_resfit.rl.learner import Learner
from rby1_resfit.rl.learner_service import Service, require_cuda
from rby1_resfit.rl.retention import best_evaluated, keep
from rby1_resfit.robot.live import Live
from rby1_resfit.safety.checks import Rejected
from rby1_resfit.tests import test_integration as fixtures


class Review(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.case = fixtures.Integration()
        self.case.setUp()

    def test_stop_and_quit_during_failure_input(self):
        for seq, result in (("0s", "F8"), ("0q", "x"), ("sx", "F8"), ("sq", "F8")):
            op = Operator()
            op.phase = "running"
            for ch in "rt" + seq:
                op.key(ch)
            self.assertTrue(op.abort)
            self.assertEqual(op.finish(), result)
            self.assertFalse(op.start(None))
            hw = Stub()
            with self.assertRaises(EndAttempt):
                Live(hw, Stub(), op).step(np.zeros(16))
            self.assertFalse(hw.mock_calls)

    def test_f8_survives_stop_keys_and_invalid_label(self):
        for key in ("x", "q"):
            env = Mock(self.case.model)
            env.keys = Operator()
            env.keys.phase = "running"
            step = env.step

            def overload(cmd, step=step, key=key):
                sent, obs, _ = step(cmd)
                return (
                    sent,
                    replace(obs, torque=np.full(26, 50.0)),
                    "x" if key == "x" else "",
                )

            env.step = overload
            env.stop = lambda env=env, key=key: env.keys.key(key)
            ep = self.case.attempt(env)
            self.assertEqual((len(ep), ep.failure_code, ep.reward[-1]), (1, "F8", 0))

    def test_zero_rejects_nonzero_before_send(self):
        def wrong(self, state, base, *args, **kwargs):
            return base.copy(), np.ones(3) * 1e-5

        with (
            patch.object(Learner, "act", wrong),
            self.assertRaisesRegex(Rejected, "Nonzero"),
        ):
            self.case.attempt(self.case.env, zero_required=True)
        self.assertEqual(self.case.env.count, 0)

    def test_failed_retry_revokes_dependents(self):
        log = StageLog(self.root / "log")
        key = {"id": 1}
        with self.assertRaises(ValueError), log.session("dry", key, 0):
            pass
        with log.session("dry", key, 1) as rows:
            rows.append({"dry": True, "samples": 1})
        with log.session("full_base", key, 1):
            pass
        with self.assertRaises(Rejected), log.session("zero", key, 1):
            pass
        for stage in ("base_only", "zero"):
            with log.session(stage, key, 1) as rows:
                rows.append({"steps": 4, "result": 1, "max_residual_q": 0.0})
        with log.session("train", key, 1):
            pass
        with self.assertRaises(Rejected), log.session("base_only", key, 1) as rows:
            rows.append({"steps": 2, "result": 0, "safety_stop": True})
        self.assertEqual(log.passes(key), ["dry"])
        with self.assertRaises(RuntimeError), log.session("dry", key, 1):
            raise RuntimeError
        self.assertEqual(log.passes(key), [])
        self.assertFalse(healthy("zero", [{"steps": 1, "result": 1}], 1))
        self.assertFalse(healthy("base_only", [], 0))

    def test_dry_baseline_no_checkpoint_or_controller(self):
        case = self.case
        port = self.root / "port.npz"
        case.port.save(port)
        safety = self.root / "site.yaml"
        safety.write_text("checkpoint_id: mock-only\nallow_real: false\n")
        args = loop.parser().parse_args(
            [
                "--dry",
                "--mode",
                "base_only",
                "--run",
                str(self.root),
                "--max-steps",
                "1",
                "--robot",
                str(loop.CONFIGS / "robot.yaml"),
                "--calibration",
                str(port),
                "--safety",
                str(safety),
            ]
        )
        site = SimpleNamespace(
            limits=case.limits,
            max_steps=1,
            timeout_ms=10,
            action_scale=case.cfg.action_scale,
            clip_q=case.cfg.clip_q,
        )
        infer = Stub(side_effect=case.policy.infer)
        infer.checkpoint_id = "mock-only"
        read_only = SimpleNamespace(read=case.env.observe)
        with (
            patch.object(loop.Site, "load", return_value=site),
            patch.object(loop, "Pi05", return_value=infer),
            patch(
                "rby1_resfit.robot.live.devices", return_value=nullcontext(read_only)
            ),
            patch("rby1_resfit.robot.live.Live") as live,
        ):
            self.assertEqual(loop.execute(args)[0]["samples"], 1)
            live.assert_not_called()
        safety.write_text("checkpoint_id: mock-only\nallow_real: true\n")
        args.dry = False
        args.real = True
        with self.assertRaises(Rejected), loop.stage_session(args):
            pass  # base_only stage must fail with no recorded results
        self.assertIn("base_only", (self.root / "stage_log.jsonl").read_text())
        args.attempts = 0
        with self.assertRaises(ValueError):
            loop.execute(args)

    def test_service_exchange_restart_and_identity(self):
        model = self.case.model
        port, limits, policy, trainer = loop.mock_state(model, 0)

        def episode(agent, name):
            return collect(
                Mock(model),
                policy,
                agent,
                model,
                port,
                limits,
                mode="eval",
                rng=np.random.default_rng(0),
                episode_id=name,
                checkpoint_id="mock-only",
            )

        demos = self.root / "demos"
        demos.mkdir()
        ep = episode(trainer.learner, "demo_000001")
        ep.save(demos / "demo_000001.npz")
        (demos / "manifest.json").write_text(
            json.dumps(
                {
                    "prefix": 20,
                    "task": policy.prompt,
                    "checkpoint_id": "mock-only",
                    "calibration_id": port.id,
                    "alignment_rule": asdict(loop.Rule()),
                    "episodes": [{"id": ep.episode_id, "transitions": len(ep)}],
                }
            )
        )
        cfg = self.root / "cfg.yaml"
        cfg.write_text(
            yaml.safe_dump(
                {
                    "learner": asdict(trainer.learner.config),
                    "training": asdict(trainer.schedule),
                }
            )
        )
        online = self.root / "online"
        online.mkdir()
        remote = self.root / "learner"

        def start(folder):
            return Service(folder, demos, device="cpu", config=cfg, synthetic=True)

        service = start(remote)
        anchor = torch.load(
            remote / "ckpt/ep000000.pt", weights_only=True, map_location="cpu"
        )
        ex = Exchange(str(remote), self.root / "cache")
        data, path = ex.receive(online, anchor)
        path.write_bytes(b"broken cache")
        self.assertEqual(ex.receive(online, anchor)[0]["episodes"], 0)
        other = start(self.root / "other")
        alt = Exchange(str(other.run), ex.cache)
        self.assertNotEqual(alt.latest()[1], path)
        with self.assertRaisesRegex(ValueError, "changed"):
            alt.receive(online, anchor)
        summary = self.root / "attempts/evaluation_1/summary.json"
        summary.parent.mkdir(parents=True)
        summary.write_text(
            json.dumps(
                {
                    "learner_id": service.run_id,
                    "mode": "eval",
                    "full_task": False,
                    "result": 1,
                    "mock": False,
                    "snapshot": path.name,
                }
            )
        )
        for _ in range(2):
            ex.publish_scores(self.root, service.run_id)
        scores = remote / "eval_scores.json"
        self.assertEqual(json.loads(scores.read_text())[path.name]["valid"], 1)
        self.assertEqual(best_evaluated(scores, run_id=service.run_id), 0)
        self.assertIsNone(best_evaluated(scores, run_id=other.run_id))
        agent = Learner.from_state_dict(data["learner"])
        episode(agent, "000001").save(online / "000001.npz")
        self.assertEqual(ex.receive(online, anchor)[0]["episodes"], 0)
        with self.assertRaises(TimeoutError):
            ex.receive(online, anchor, max_lag=0, timeout=0)
        self.assertGreater(service.poll()[0]["updates"], 0)
        self.assertEqual(start(remote).done, 1)
        self.assertEqual(ex.receive(online, anchor)[0]["episodes"], 1)
        with self.assertRaisesRegex(ValueError, "history"):
            ex.receive(self.root / "empty", anchor)
        (online / "000001.npz").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "history"):
            ex.receive(online, anchor)

    def test_retention_and_no_implicit_cpu(self):
        self.assertEqual(keep(range(31), best=2), {0, 2, 25, 28, 29, 30})
        with self.assertRaises(SystemExit):
            require_cuda("cpu")
