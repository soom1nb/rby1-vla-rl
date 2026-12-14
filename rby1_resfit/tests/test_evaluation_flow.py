"""Synthetic data only. No network access or hardware startup."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av
import numpy as np

from rby1_resfit.executor.evaluation import export_full
from rby1_resfit.executor.kinematics import ModelM
from rby1_resfit.executor.loop import execute, parser
from rby1_resfit.executor.operator_keys import Operator
from rby1_resfit.executor.run import Mock, mock_setup
from rby1_resfit.executor.stage_detector import Rule
from rby1_resfit.safety.checks import Rejected
from rby1_resfit.tools import ab_assign, sample_starts


class EvaluationFlow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "experiment"

    def attempt(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return execute(parser().parse_args(["--run", str(self.root), *args]))

    def test_pair_resume_and_video(self):
        ab_assign.plan(self.root, 1, 17)
        (first,) = self.attempt("--mode", "blind")
        with self.assertRaisesRegex(ValueError, "setup changed"):
            self.attempt("--mode", "blind", "--max-steps", "30")
        (second,) = self.attempt("--mode", "blind")
        self.assertEqual(self.attempt("--mode", "blind"), [])
        self.assertEqual(first["reset_seed"], second["reset_seed"])
        self.assertEqual({first["label"], second["label"]}, {"A", "B"})
        self.assertEqual(ab_assign.score(self.root)["paired"]["complete"], 1)
        sheet = self.root / "scores.csv"
        sheet.write_text(sheet.read_text().replace(first["front_video"], "wrong.mp4"))
        with self.assertRaisesRegex(ValueError, "Prior score"):
            self.attempt("--mode", "blind")
        for record in (first, second):
            self.assertEqual(record["mode"], "blind")
            for key in ("front_video", "left_video"):
                path = self.root / record[key]
                frames = json.loads((path.parent / "frames.json").read_text())
                self.assertEqual(frames[-1]["after_commands"], record["steps"])
                with av.open(str(path)) as container:
                    self.assertEqual(
                        sum(1 for _ in container.decode(video=0)), len(frames)
                    )

    def test_full_task_requires_stage_review(self):
        (trial,) = self.attempt("--mode", "eval", "--full-task")
        self.assertGreater(trial["alignment_step"], 0)
        folder = (self.root / trial["front_video"]).parent
        output = self.root / "reviewed.csv"
        with self.assertRaisesRegex(ValueError, "Review both"):
            export_full(self.root, output, {}, mock=True)
        review = {folder.name: {"through": "insert"}}
        summary = export_full(self.root, output, review, mock=True)
        stages = summary["residual_sync"]["stages"]
        self.assertEqual(tuple(stages), ab_assign.STAGES)
        self.assertEqual(stages["head_grasp"]["overall"]["rate"], 1)
        self.assertFalse((self.root / "online").exists())

    def test_operator_early_failure_codes(self):
        for code in "01":
            for full in (True, False):
                op = Operator(full_task=full)
                op.phase = "running"
                op.key("0")
                op.key(code)
                self.assertEqual(op.decision, "F" + code if full else "failure")

    def test_starts_exclude_training_and_require_manual_match(self):
        model = ModelM()
        port, _, _ = mock_setup(model)
        obs = Mock(model).observe()
        self.root.mkdir()
        states = np.tile(obs.state, (12, 1))
        states[3:6, 14:] = (0, 1)
        meta = {
            "episode_index": 0,
            "task": sample_starts.task(),
            "demo_type": "full",
            "align_start_frame": 10,
            "torque_file": "telemetry.npz",
        }
        review = SimpleNamespace(approved=[meta], excluded={}, records=[{}])
        np.savez(self.root / meta["torque_file"], position=np.tile(obs.q, (12, 1)))
        frames = {"observation.state": SimpleNamespace(to_pylist=states.tolist)}
        with (
            patch.object(sample_starts, "review_episodes", return_value=review),
            patch.object(sample_starts, "read_frames", return_value=frames),
        ):
            data = sample_starts.build(
                self.root, port, Rule(), "train", meta_dir=self.root
            )
            with self.assertRaisesRegex(ValueError, "training pose"):
                sample_starts.build(
                    self.root,
                    port,
                    Rule(),
                    "evaluation",
                    exclude=data,
                    meta_dir=self.root,
                )
            states[3:6, 14:] = (1, 0)
            with self.assertRaisesRegex(ValueError, "handover"):
                sample_starts.build(
                    self.root, port, Rule(), "train", meta_dir=self.root
                )
        path = self.root / "train.json"
        path.write_text(json.dumps(data))
        ref = sample_starts.load(path, "train", model, port)["starts"][0]
        self.assertEqual(ref["frame"], 10)
        check = sample_starts.StartCheck(ref, [0.001] * 4, model)
        check(obs)
        obs.state[-1] = 1
        with self.assertRaises(Rejected):
            check(obs)
