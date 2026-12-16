"""M3-03 Wilson ranking, pilot_report full-task box, unify_task copy, stage floors, full_task and teleop_step."""

import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd
import yaml

from rby1_resfit.data.qa_episodes import CAMERAS, JOINTS
from rby1_resfit.data.unify_task import unify
from rby1_resfit.rl import retention
from rby1_resfit.safety.config import Stages, load_safety
from rby1_resfit.tests.test_safety_config import write_safety
from rby1_resfit.tools import pilot_report as pr


class WilsonRanking(unittest.TestCase):
    def test_one_lucky_episode_does_not_beat_a_long_record(self):
        self.assertLess(retention.wilson_lower(1, 1), retention.wilson_lower(18, 20))
        self.assertAlmostEqual(retention.wilson_lower(0, 5), 0.0)
        with TemporaryDirectory() as d:
            scores = Path(d) / "scores.json"
            scores.write_text(json.dumps({
                "ep000010.pt": {"success": 18, "valid": 20, "run_id": "a"},
                "ep000020.pt": {"success": 1, "valid": 1, "run_id": "a"},
            }))
            self.assertEqual(retention.best_evaluated(scores, run_id="a"), 10)


class _Model:
    def target(self, q, action):
        return np.r_[action[:3], q[3:]]

    def fk(self, q, *, right=False):
        t = np.eye(4)
        t[:3, 3] = q[3:6] if right else q[:3]
        return t


class _Port:
    def error(self, t):
        return np.r_[t[:3, 3], 0.0, 0.0, 0.0]


class FullTaskBox(unittest.TestCase):
    def test_box_covers_whole_episodes_and_steps_use_p95(self):
        episodes = []
        for i, n in enumerate((10, 20, 100)):
            q = np.zeros((n, 26))
            if n == 100:
                q[:, 0] = np.linspace(-0.1, 0.2, n)
                q[:, 4] = 0.5
            episodes.append(pr.Recorded(i, 5, None, np.zeros((n, 16)), q))
        box = pr.full_task(episodes, _Port(), _Model())
        np.testing.assert_allclose(box["left_min_m"], [-0.11, -0.01, -0.01])
        np.testing.assert_allclose(box["left_max_m"], [0.21, 0.01, 0.01])
        np.testing.assert_allclose(box["right_max_m"], [0.02, 0.52, 0.02])
        self.assertEqual(box["max_steps"], math.ceil(1.2 * np.percentile([10, 20, 100], 95)))
        out = pr.safety_candidates({}, {}, {}, {}, {}, None, box)
        raw = yaml.safe_load((Path(pr.__file__).resolve().parents[1] / "configs/safety.yaml").read_text())
        self.assertEqual(set(out["full_task"]), set(raw["full_task"]))
        self.assertEqual(out["full_task"]["max_steps"], box["max_steps"])


FINAL, OLD = "final prompt", "old prompt"


class UnifyTask(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / "raw"
        self.meta = self.base / "raw_resfit_meta"
        prompts = patch("rby1_resfit.data.unify_task.task_prompts", return_value=(FINAL, frozenset({OLD})))
        prompts.start()
        self.addCleanup(prompts.stop)
        tasks = [FINAL, OLD, OLD]
        orders = [None, "final", None]
        n = 2
        (self.source / "meta/episodes/chunk-000").mkdir(parents=True)
        (self.source / "data/chunk-000").mkdir(parents=True)
        (self.meta / "episodes").mkdir(parents=True)
        features = {k: {"dtype": "float32", "shape": [16], "names": JOINTS} for k in ("action", "observation.state")}
        features.update({c: {"dtype": "video", "shape": [4, 4, 3]} for c in CAMERAS})
        info = {"codebase_version": "v3.0", "robot_type": "rby1", "fps": 30, "features": features,
                "total_episodes": 3, "total_frames": 3 * n, "total_tasks": 2}
        (self.source / "meta/info.json").write_text(json.dumps(info))
        pd.DataFrame({"task_index": [0, 1]}, index=pd.Index([FINAL, OLD], name="task")).to_parquet(
            self.source / "meta/tasks.parquet")
        pd.DataFrame({
            "episode_index": [0, 1, 2], "length": [n] * 3, "tasks": [[t] for t in tasks],
            "dataset_from_index": [0, n, 2 * n], "dataset_to_index": [n, 2 * n, 3 * n],
        }).to_parquet(self.source / "meta/episodes/chunk-000/file-000.parquet")
        pd.DataFrame({
            "episode_index": np.repeat([0, 1, 2], n), "task_index": np.repeat([0, 1, 1], n),
        }).to_parquet(self.source / "data/chunk-000/file-000.parquet")
        for i, (task, order) in enumerate(zip(tasks, orders, strict=True)):
            meta = {"episode_index": i, "task": task, **({"task_order": order} if order else {})}
            (self.meta / f"episodes/episode_{i:06d}.json").write_text(json.dumps(meta))

    def test_copy_has_one_prompt_and_the_source_is_untouched(self):
        out = self.base / "onetask"
        report = unify(self.source, out)
        self.assertEqual(report["unified_sidecars"], ["episodes/episode_000001.json"])
        self.assertEqual(json.loads((out / "meta/info.json").read_text())["total_tasks"], 1)
        tasks = pd.read_parquet(out / "meta/tasks.parquet")
        self.assertEqual((list(tasks.index), list(tasks["task_index"])), ([FINAL], [0]))
        self.assertEqual(set(pd.read_parquet(out / "data/chunk-000/file-000.parquet")["task_index"]), {0})
        episodes = pd.read_parquet(out / "meta/episodes/chunk-000/file-000.parquet")
        self.assertTrue(all(list(t) == [FINAL] for t in episodes["tasks"]))
        side = out / "resfit_meta"
        self.assertEqual(report["meta_dir"], str(side))
        self.assertFalse(out.with_name("onetask_resfit_meta").exists())
        one = json.loads((side / "episodes/episode_000001.json").read_text())
        self.assertEqual((one["task"], one["original_task"]), (FINAL, OLD))
        self.assertEqual(json.loads((side / "episodes/episode_000002.json").read_text())["task"], OLD)  # stays excluded
        self.assertEqual(json.loads((self.source / "meta/info.json").read_text())["total_tasks"], 2)
        self.assertEqual(len(pd.read_parquet(self.source / "meta/tasks.parquet")), 2)
        self.assertIn(1, set(pd.read_parquet(self.source / "data/chunk-000/file-000.parquet")["task_index"]))
        self.assertEqual(json.loads((self.meta / "episodes/episode_000001.json").read_text())["task"], OLD)

    def test_embedded_records_do_not_share_writable_files_with_the_source(self):
        self.meta.rename(self.source / "resfit_meta")
        out = self.base / "copy"
        unify(self.source, out)
        record = Path("resfit_meta/episodes/episode_000000.json")
        self.assertFalse((out / record).samefile(self.source / record))
        self.assertEqual(json.loads((out / record).read_text())["task"], FINAL)

    def test_confirmed_task_copy_records_provenance_and_drops_stale_hashes(self):
        (self.source / "session.json").write_text("archive")
        (self.meta / "session.json").write_text("root")
        out = self.base / "reviewed"
        result = unify(self.source, out, confirm_current_task=True)
        self.assertEqual(len(result["unified_sidecars"]), 2)
        self.assertFalse((out / "session.json").exists())
        self.assertFalse((out / "resfit_meta/session.json").exists())
        self.assertEqual((self.source / "session.json").read_text(), "archive")
        self.assertEqual((self.meta / "session.json").read_text(), "root")
        name = "episodes/episode_000002.json"
        copy = json.loads((out / "resfit_meta" / name).read_text())
        self.assertEqual((copy["task"], copy["original_task"], copy["task_order"]), (FINAL, OLD, "final"))
        self.assertNotIn("task_order", json.loads((self.meta / name).read_text()))

    def test_bulk_confirmation_cannot_override_an_explicit_legacy_order(self):
        path = self.meta / "episodes/episode_000002.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), task_order="legacy")))
        with self.assertRaisesRegex(ValueError, "incompatible"):
            unify(self.source, self.base / "rejected", confirm_current_task=True)

    def test_prompt_mismatch_and_existing_output_are_refused(self):
        (self.meta / "episodes/episode_000000.json").write_text(json.dumps({"episode_index": 0, "task": OLD}))
        with self.assertRaisesRegex(ValueError, "prompts differ"):
            unify(self.source, self.base / "a")
        self.assertFalse((self.base / "a").exists())
        (self.base / "b").mkdir()
        with self.assertRaises(FileExistsError):
            unify(self.source, self.base / "b")


class SafetySections(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_stage_floors(self):
        self.assertEqual(Stages(30.0, 10, 10).below_floor(), [])
        self.assertEqual(len(Stages(29.0, 9, 10).below_floor()), 2)

    def test_full_task_needs_every_value(self):
        self.assertIsNone(load_safety(write_safety(self.folder)).full_task)
        whole = {"left_min_m": [-0.3, -0.3, -0.3], "left_max_m": [0.3, 0.3, 0.3],
                 "right_min_m": [-1.0, -1.0, 0.0], "right_max_m": [1.0, 1.0, 1.5], "max_steps": 900}
        task = load_safety(write_safety(self.folder, full_task=whole)).full_task
        self.assertEqual(task.max_steps, 900)
        self.assertIsNone(load_safety(write_safety(self.folder, full_task={**whole, "max_steps": None})).full_task)
        with self.assertRaises(ValueError):
            load_safety(write_safety(self.folder, full_task={**whole, "max_steps": 0}))

    def test_teleop_step_is_its_own_positive_value(self):
        seven = {"right": [0.05] * 7, "left": [0.04] * 7}
        safety = load_safety(write_safety(self.folder, **{"reset.teleop_step_rad": seven}))
        np.testing.assert_allclose(safety.reset.teleop_step, [0.05] * 7 + [0.04] * 7)
        with self.assertRaises(ValueError):
            load_safety(write_safety(self.folder, **{"reset.teleop_step_rad": {"right": [0.0] * 7, "left": [0.04] * 7}}))


if __name__ == "__main__":
    unittest.main()
