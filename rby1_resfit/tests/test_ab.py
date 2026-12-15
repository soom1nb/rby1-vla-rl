import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rby1_resfit.tools.ab_assign import FULL, SCORES, STAGES, full, plan, score


def write_sheet(path, columns, rows):
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, columns)
        writer.writeheader()
        writer.writerows(rows)


def read_sheet(path):
    with path.open(newline="") as file:
        return list(csv.DictReader(file))


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "evaluation"
        self.sheet = self.folder / "scores.csv"

    def test_order_and_identity_independently_randomized_and_private(self):
        starts = {"excluded": 100, "rack3": 3, "rack5": 5}
        with patch("secrets.SystemRandom") as random_source:
            random_source.return_value.sample.side_effect = [
                ["base", "residual"],
                ["B", "A"],
                ["residual", "base"],
                ["A", "B"],
            ]
            plan(self.folder, 2, 31, starts=starts, training_seeds=[100])
        key = self.folder / "ab_key.json"
        self.assertEqual(key.stat().st_mode & 0o077, 0)
        rows = read_sheet(self.sheet)
        self.assertNotIn("residual", self.sheet.read_text())
        self.assertEqual([r["label"] for r in rows], list("BAAB"))
        self.assertEqual({r["start_id"] for r in rows}, {"rack3", "rack5"})
        for pair in (rows[:2], rows[2:]):
            self.assertEqual(pair[0]["reset_seed"], pair[1]["reset_seed"])
        with self.assertRaises(FileExistsError):
            plan(self.folder, 4, 3)

    def test_rejects_training_overlap(self):
        with self.assertRaises(ValueError):
            plan(self.folder, 1, 42, training_seeds=[42])
        with self.assertRaises(ValueError):
            plan(self.folder, 2, 1, starts={"scene1": 3, "scene2": 5}, training_seeds=[5])
        self.assertFalse(self.folder.exists())

    def test_results_are_required_before_unblinding(self):
        plan(self.folder, 2, 5)
        with (
            patch.object(Path, "read_text", side_effect=AssertionError("premature unblind")),
            self.assertRaisesRegex(ValueError, "definite result"),
        ):
            score(self.folder)

    def test_valid_trials_and_complete_pairs_have_separate_denominators(self):
        plan(self.folder, 5, 2)
        scores = read_sheet(self.sheet)
        key = json.loads((self.folder / "ab_key.json").read_text())["trials"]
        outcomes = {"base": "10100", "residual": "1100x"}
        for row, assignment in zip(scores, key, strict=True):
            result = outcomes[assignment["policy"]][assignment["pair"] - 1]
            row.update(
                result=result, front_video="front1", left_video="left1", steps=str(10 * assignment["pair"])
            )
            if result == "0":
                row["failure_code"] = "F5"
            if result == "x":
                row.update(note="dropped feed", safety_events="stop|stop")
        write_sheet(self.sheet, SCORES, scores)
        report = score(self.folder)
        self.assertEqual(report["base"]["rate"], 0.4)
        residual = report["residual"]
        self.assertEqual(residual["n"], 4)
        self.assertEqual(residual["rate"], 0.5)
        self.assertEqual(residual["invalid"], 1)
        self.assertAlmostEqual(residual["wilson95"][0], 0.15004, places=5)
        self.assertAlmostEqual(residual["wilson95"][1], 0.84996, places=5)
        self.assertEqual(residual["success_steps"]["median"], 15)
        self.assertEqual(residual["success_steps"]["iqr"], 5)
        self.assertEqual(residual["failures"], {"F5": 2})
        self.assertEqual(residual["safety_events"], {"stop": 2})
        self.assertEqual(
            report["paired"],
            {
                "complete": 4,
                "excluded": 1,
                "base_only": 1,
                "residual_only": 1,
                "both_succeeded": 1,
                "both_failed": 1,
                "difference_percentage_points": 0,
            },
        )
        scores[0]["reset_seed"] = "9999999999999"
        write_sheet(self.sheet, SCORES, scores)
        with self.assertRaisesRegex(ValueError, "original schedule"):
            score(self.folder)

    def test_invalid_records_and_no_evaluable_pairs(self):
        plan(self.folder, 1, 8)
        scores = read_sheet(self.sheet)
        for row in scores:
            row.update(result="x", note="DAQ outage")
        write_sheet(self.sheet, SCORES, scores)
        report = score(self.folder)
        self.assertIsNone(report["base"]["rate"])
        self.assertIsNone(report["residual"]["wilson95"])
        self.assertIsNone(report["paired"]["difference_percentage_points"])
        for bad in ({"note": ""}, {"result": "0", "failure_code": "F1"}, {"result": "1", "steps": "4"}):
            write_sheet(self.sheet, SCORES, [dict(scores[0], **bad), scores[1]])
            with self.assertRaises(ValueError):
                score(self.folder)
        write_sheet(self.sheet, SCORES, [scores[0], scores[0]])
        with self.assertRaises(ValueError):
            score(self.folder)

    def test_full_task_grouping_and_stage_denominators(self):
        plan(self.folder, 1, 9, full_trials=5)
        sheet = self.folder / "full.csv"
        rows = read_sheet(sheet)
        for i, (row, stages) in enumerate(
            zip(rows, ("111111", "111110", "110000", "000000", "111111"), strict=True)
        ):
            row.update(dict(zip(STAGES, stages, strict=True)))
            row.update(
                policy="residual" if i < 4 else "base",
                executor="sync" if i < 4 else "async",
                result=stages[-1],
                failure_code=("", "F5", "F2", "F0", "")[i],
                steps=80,
                residual_on_step="0" if i < 2 else "",
                front_video="cam0",
                left_video="cam1",
            )
        write_sheet(sheet, FULL, rows)
        result = full(sheet)
        self.assertEqual(result["base_async"]["rate"], 1)
        self.assertEqual(result["residual_sync"]["rate"], 0.25)
        stages = result["residual_sync"]["stages"]
        self.assertEqual(stages["insert"]["overall"]["rate"], 0.25)
        self.assertEqual(stages["insert"]["given_previous"]["rate"], 0.5)
        self.assertEqual(stages["align"]["given_previous"]["n"], 2)
        rows[0]["handover"] = "0"
        write_sheet(sheet, FULL, rows)
        with self.assertRaises(ValueError):
            full(sheet)
