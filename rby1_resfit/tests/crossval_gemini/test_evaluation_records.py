"""I-01 residual rows without a gate start, I-08 mixed full-task setups, I-06 non-finite start errors."""

import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.evaluation import export_full
from rby1_resfit.tests.test_ab import read_sheet, write_sheet
from rby1_resfit.tools import sample_starts
from rby1_resfit.tools.ab_assign import FULL, STAGES, full, plan
from rby1_resfit.tools.sample_starts import StartCheck


class EvaluationRecords(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_residual_success_without_a_gate_start_is_scored(self):
        folder = self.root / "evaluation"
        plan(folder, 1, 9, full_trials=1)
        sheet = folder / "full.csv"
        (row,) = read_sheet(sheet)
        row.update(dict.fromkeys(STAGES, "1"), policy="residual", executor="sync", result="1", failure_code="",
                   steps=80, residual_on_step="", front_video="cam0", left_video="cam1")
        write_sheet(sheet, FULL, [row])
        self.assertEqual(full(sheet)["residual_sync"]["rate"], 1)

    def test_export_full_refuses_mixed_setups(self):
        run = self.root / "run"
        run.mkdir()
        base = {"stage": "full", "result": "1", "mock": True, "safety": "s", "mode": "eval", "actor_sha256": "a"}
        for change in ({"code": "c2"}, {"safety": "s2"}, {"actor_sha256": "b"}):
            with self.subTest(change=change):
                rows = [dict(base, code="c1"), {**base, "code": "c1", **change}]
                (run / "cycle_log.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
                with self.assertRaisesRegex(ValueError, "mix"):
                    export_full(run, self.root / "full.csv", {}, mock=True)

    def test_start_errors_stay_json_when_the_deviation_is_not_finite(self):
        check = StartCheck({}, [0.01, 0.1, 0.1, 0.2], model=None)
        with patch.object(sample_starts, "deviation", return_value=np.array([math.nan, 0.0, math.inf, 0.0])):
            with self.assertRaises(Exception):
                check(None)
        self.assertEqual(json.loads(json.dumps(check.errors, allow_nan=False)), [[None, 0.0, None, 0.0]])


if __name__ == "__main__":
    unittest.main()
