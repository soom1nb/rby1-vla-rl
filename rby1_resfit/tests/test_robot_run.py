"""robot_run without a robot: refusals, the stage chain and its evidence, mock stages, Q6."""

import contextlib
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import torch
import yaml

from rby1_resfit.executor import robot_run
from rby1_resfit.rl.learner_service import Service
from rby1_resfit.rl.replay import Episode
from rby1_resfit.safety.config import DEFAULT, load_safety
from rby1_resfit.tests.test_safety_config import write_safety


def run_main(*argv) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        robot_run.main([str(a) for a in argv])
    return out.getvalue()


def lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


class RobotRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.dir = TemporaryDirectory()
        cls.root = Path(cls.dir.name)
        with contextlib.redirect_stdout(io.StringIO()):
            cls.files = robot_run.mock_setup(cls.root / "mock")

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def setUp(self):
        self.log = self.root / f"stage_log_{self.id().rsplit('.', 1)[-1]}.jsonl"
        patcher = patch.object(robot_run, "STAGE_LOG", self.log)
        patcher.start()
        self.addCleanup(patcher.stop)

    def mock(self, stage, run, *extra):
        f = self.files
        return run_main(stage, "--mock", "--run", self.root / run, "--calibration", f["port.npz"],
                        "--safety", f["safety.yaml"], "--init", f["init.pt"], *extra)

    def test_real_stages_refused_before_any_connection(self):
        f = self.files
        approved = write_safety(self.root, approved_by="tester")
        config = self.root / "robot_real.yaml"
        cfg = yaml.safe_load(robot_run.ROBOT_CONFIG.read_text())
        cfg["executor"]["allow_real"] = True
        config.write_text(yaml.safe_dump(cfg))
        args = ["--run", self.root / "real", "--calibration", f["port.npz"], "--checkpoint-id", "pi",
                "--init", f["init.pt"]]
        cases = [
            (["dry", "--safety", DEFAULT, "--real"], "결정 필요"),
            (["dry", "--safety", approved], "--real"),  # B8: dry connects, so it needs --real too
            (["base_only", "--safety", approved, "--real"], "allow_real"),
            (["base_only", "--safety", f["safety.yaml"], "--real", "--config", config], "approved_by"),
            (["base_only", "--safety", approved, "--mock", "--real"], "--mock"),
            (["dry", "--safety", approved, "--real", "--config", config], "mock → dry"),
            (["zero", "--safety", approved, "--real", "--config", config], "base_only"),
        ]
        for extra, message in cases:
            with self.subTest(extra=extra), self.assertRaises(SystemExit) as caught:
                run_main(extra[0], *args, *extra[1:])
            self.assertIn(message, str(caught.exception.code))
        self.assertFalse((self.root / "real").exists())

    def test_cli_cannot_lower_stage_thresholds(self):
        for argv in (["base_only", "--attempts", "1"], ["dry", "--seconds", "1"], ["zero", "--stage-log", "x"],
                     ["base_only", "--max-steps", "1"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                robot_run.parser().parse_args([*argv, "--run", "r", "--calibration", "p", "--init", "i"])

    def test_mock_stage_unlocks_dry_for_this_code_only(self):
        out = run_main("mock", "--run", self.root / "mockrun")
        entry = lines(self.log)[-1]
        self.assertTrue(entry["passed"], out)
        self.assertEqual(set(entry["stages"]), {"base_only", "zero", "train", "eval", "full", "ab"})
        safety = load_safety(self.files["safety.yaml"])
        key = {"code": robot_run.code_version(), "safety": "s", "calibration": "c", "pi05": "p", "init": "i",
               "mock": False}
        log = robot_run.StageLog(self.log)
        self.assertEqual(log.passes(key, safety), ["mock"])
        self.assertEqual(log.passes(dict(key, code="other"), safety), [])
        log.require("dry", key, safety)
        with self.assertRaises(SystemExit):
            log.require("base_only", key, safety)
        # Changed evidence no longer counts.
        records = Path(entry["evidence"]["records"])
        records.write_text(records.read_text() + "\n")
        self.assertEqual(log.passes(key, safety), [])

    def test_chain_needs_evidence_and_thresholds_and_reruns_revoke(self):
        safety = load_safety(self.files["safety.yaml"])  # base_only_attempts 2, zero_attempts 2
        key = {"code": "c0", "safety": safety.digest, "calibration": "c", "pi05": "p", "init": "i", "mock": False}
        log = robot_run.StageLog(self.log)
        folder = self.root / "chain"
        folder.mkdir()

        def passed(stage, rows, k=key):
            path = folder / f"{stage}_{len(list(folder.iterdir()))}.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in rows))
            log.record(stage, k, True, evidence=robot_run._evidence(folder, path, rows))

        good = {"result": "1", "max_residual_q": 0.0}
        log.record("mock", {"code": "c0"}, True)  # a hand-written pass without evidence
        self.assertEqual(log.passes(key, safety), [])
        passed("mock", [{"stage": "base_only", "passed": True}], {"code": "c0"})
        dry = {"frames": 30, "blocking_events": {}, "stop_key_checked": True, "age_p99_s": 0.01, "pause_max_s": 0.01}
        passed("dry", [dict(dry, frames=29)])  # below stages.dry_seconds
        self.assertEqual(log.passes(key, safety), ["mock"])
        passed("dry", [dry])
        passed("base_only", [good])  # one valid attempt, two required
        self.assertEqual(log.passes(key, safety), ["mock", "dry"])
        passed("base_only", [good, dict(good, result="0", failure_code="F8")])
        self.assertEqual(log.passes(key, safety), ["mock", "dry"])
        passed("base_only", [good, dict(good, result="0", failure_code="F5")])
        passed("zero", [good, dict(good, max_residual_q=1e-9)])  # B17: exact equality
        self.assertEqual(log.passes(key, safety), ["mock", "dry", "base_only"])
        passed("zero", [good, good, {"result": "not_started", "zero_check": True}])
        self.assertEqual(log.passes(key, safety), ["mock", "dry", "base_only"])
        passed("zero", [good, good])
        self.assertEqual(log.passes(key, safety), ["mock", "dry", "base_only", "zero"])
        self.assertEqual(log.passes(dict(key, init="other"), safety), ["mock"])  # mock is keyed by code only
        log.record("dry", key, False, status="started")  # an interrupted dry rerun revokes everything after it
        self.assertEqual(log.passes(key, safety), ["mock"])

    def test_mock_stages_flow(self):
        f, run = self.files, self.root / "run"
        self.mock("base_only", "run", "--mock-verdicts", "1,05")
        cycle = lines(run / "cycle_log.jsonl")
        self.assertEqual([r["result"] for r in cycle], ["1", "0"])
        self.assertTrue(all(r["sha256"] and r["code"] and r["safety"] for r in cycle))
        self.assertIn("reset_s", cycle[-1])
        self.assertFalse(self.log.exists())  # --mock never writes the stage log
        self.mock("zero", "run")
        zero = lines(run / "cycle_log.jsonl")[-2:]
        self.assertEqual([r["max_residual_q"] for r in zero], [0.0, 0.0])
        learner = Path(f["learner"])
        self.mock("train", "run", "--learner", learner, "--demos", f["demos"], "--rl-config", f["rl.yaml"],
                  "--episodes", 3, "--mock-verdicts", "1,s,05")
        online = sorted(p.name for p in (run / "online").glob("*.npz"))
        self.assertEqual(online, ["000001.npz", "000002.npz", "000003.npz"])
        self.assertEqual(sorted(p.name for p in (learner / "online").glob("*.npz")), online)
        stopped = Episode.load(run / "online/000002.npz")
        self.assertEqual((stopped.failure_code, stopped.reward[-1]), ("F8", 0))
        latest = json.loads((learner / "actor/latest.json").read_text())
        self.assertEqual(latest["episodes"], 3)
        train = lines(run / "cycle_log.jsonl")[-3:]
        self.assertTrue(all(r["lag"] <= 1 and "learner_wait_s" in r and r["learner_id"] for r in train))
        trained = learner / "actor" / latest["file"]
        self.assertGreater(torch.load(trained, weights_only=True)["learner"]["updates"], 0)
        with self.assertRaisesRegex(SystemExit, "init.pt"):
            run_main("zero", "--mock", "--run", run, "--calibration", f["port.npz"], "--safety", f["safety.yaml"],
                     "--init", trained)
        service = Service(learner, Path(f["demos"]), device="cpu", config=Path(f["rl.yaml"]), synthetic=True)
        self.assertEqual(service.done, 3)
        self.mock("eval", "run", "--learner", learner, "--attempts", 1)
        self.assertEqual(json.loads((learner / "eval_scores.json").read_text()), {})  # mock never ranks snapshots

    def test_actor_must_carry_the_safety_alignment_rule(self):
        f = self.files
        other = write_safety(self.root, **{"gate.near_m": 0.04})
        with self.assertRaisesRegex(SystemExit, "alignment_rule"):
            run_main("zero", "--mock", "--run", self.root / "rulerun", "--calibration", f["port.npz"],
                     "--safety", other, "--init", f["init.pt"])

    def test_full_task_turns_the_residual_on_after_the_regrasp(self):
        self.mock("full", "fullrun", "--attempts", 1, "--mock-steps", 25, "--checkpoint", self.files["init.pt"])
        (record,) = lines(self.root / "fullrun/cycle_log.jsonl")
        self.assertEqual((record["result"], record["full_task"], record["alignment_step"]), ("1", True, 13))
        # Success key before the regrasp ends, then q.
        self.mock("full", "fullrun2", "--attempts", 1, "--mock-steps", 8, "--mock-verdicts", "1,q")
        early, quit = lines(self.root / "fullrun2/cycle_log.jsonl")
        self.assertEqual((early["result"], quit["result"]), ("x", "x"))
        self.assertIn("alignment", early["reason"])

    def test_unexpected_error_is_invalid_and_the_session_continues(self):
        calls = []
        original = robot_run.run_attempt

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("injected")
            return original(*args, **kwargs)

        with patch.object(robot_run, "run_attempt", flaky):
            self.mock("base_only", "q6run")
        cycle = lines(self.root / "q6run/cycle_log.jsonl")
        self.assertEqual([r["result"] for r in cycle], ["x", "1", "1"])
        self.assertEqual(cycle[0]["reason"], "error: RuntimeError: injected")

    def test_ab_is_blind(self):
        from rby1_resfit.tools.ab_assign import plan

        plan(self.root / "abplan", 2, 7)
        out = self.mock("ab", "abrun", "--ab-dir", self.root / "abplan", "--checkpoint", self.files["init.pt"])
        self.assertNotIn("residual", out)
        self.assertNotIn("policy", out)
        rows = (self.root / "abrun/ab_runs.csv").read_text().splitlines()
        self.assertEqual(rows[0].split(","), list(robot_run.AB_COLUMNS))
        self.assertEqual(len(rows), 5)
        self.assertNotIn("max_residual_q", out)


if __name__ == "__main__":
    unittest.main()
