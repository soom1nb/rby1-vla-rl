"""Offline synthetic fixtures. No camera, LeRobot import or model download."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from rby1_resfit.data.qa_episodes import (
    CAMERAS,
    JOINTS,
    recording_repo,
    review_episodes,
    task_prompts,
    select_episodes,
    validate_episode,
)
from rby1_resfit.data import edit_stage_meta
from rby1_resfit.data.stage_recorder import STATE_FIELDS
from third_party.lerobot_conversion.convert_v3_to_v2 import convert_dataset

TASK, LEGACY = task_prompts()
OLD_TASK = "pick up the connector, hand it over to the other hand, and insert it into the port"
PILOT = "local/rby1_connector_pilot"
PRODUCTION = "local/rby1_connector_insertion"


def set_task_order(raw: Path, episode: int, order: str) -> None:
    meta = raw.with_name(raw.name + "_resfit_meta")
    argv = ["edit_stage_meta", "--meta-dir", str(meta), "--episode", str(episode), "--task-order", order]
    with patch("sys.argv", argv), patch("builtins.print"):
        edit_stage_meta.main()


def make_source(root: Path, n: int = 5, task: str = TASK) -> Path:
    """Four synthetic episodes in a shared shard. Only IDs 1 and 3 should pass."""
    folder = root.with_name(root.name + "_resfit_meta")
    for p in ("episodes", "torque"):
        (folder / p).mkdir(parents=True)
    for p in ("data/chunk-000", "meta/episodes/chunk-000"):
        (root / p).mkdir(parents=True)
    features = {
        k: {"shape": [16], "dtype": "float32", "names": JOINTS} for k in ("action", "observation.state")
    }
    for key in CAMERAS:
        h, w = (16, 24) if key.endswith("front") else (24, 16)
        features[key] = {
            "shape": [h, w, 3],
            "dtype": "video",
            "info": {"video.fps": 30},
        }
        src = root / f"videos/{key}/chunk-000/file-000.mp4"
        src.parent.mkdir(parents=True)
        with av.open(str(src), "w") as enc:
            stream = enc.add_stream("libx264", rate=30)
            stream.height, stream.width, stream.pix_fmt = h, w, "yuv420p"
            stream.options = {"crf": "0", "g": "128", "sc_threshold": "0"}
            for i in range(n * 4):
                frame = np.full((h, w, 3), 20 + (i // n) * 55, dtype="uint8")
                enc.mux(stream.encode(av.VideoFrame.from_ndarray(frame, format="rgb24")))
            enc.mux(stream.encode())
    info = {
        "codebase_version": "v3.0",
        "fps": 30,
        "robot_type": "rby1",
        "features": features,
        "total_episodes": 4,
        "total_frames": n * 4,
        "total_tasks": 1,
        "chunks_size": 1000,
    }
    (root / "meta/info.json").write_text(json.dumps(info))
    frames, records = [], []
    for i in range(4):
        rec = {
            "episode_index": i,
            "length": n,
            "dataset_from_index": n * i,
            "dataset_to_index": n * (i + 1),
            "data/chunk_index": 0,
            "data/file_index": 0,
            "tasks": [task],
        }
        for key in CAMERAS:
            prefix = f"videos/{key}/"
            rec[prefix + "chunk_index"] = rec[prefix + "file_index"] = 0
            rec[prefix + "from_timestamp"] = i * n / 30
            rec[prefix + "to_timestamp"] = (i + 1) * n / 30
            for k in ("min", "max", "mean", "std"):
                value = 0 if k == "std" else (20 + i * 55) / 255
                rec[f"stats/{key}/{k}"] = [[[value]]] * 3
            rec[f"stats/{key}/count"] = [n]
        records.append(rec)
        for t in range(n):
            frames.append(
                {
                    "episode_index": i,
                    "frame_index": t,
                    "task_index": 0,
                    "index": n * i + t,
                    "timestamp": t / 30,
                    "observation.state": [float(i)] * 16,
                    "action": [float(i)] * 16,
                }
            )
        outcome = "failure" if i == 0 else "success"
        meta = {
            "episode_index": i,
            "success": i != 0,
            "outcome": outcome,
            "mock": i == 2,
            "insert_hand": "left",
            "keys": [{"key": "1"}],
            "demo_type": "full",
            "num_frames": n,
            "fps": 30,
            "align_start_frame": 1,
            "robot_model": "m",
            "robot_version": "1.2",
            "task": task,
            "repo_id": PILOT,
            "torque_file": f"torque/episode_{i:06d}.npz",
        }
        (folder / f"episodes/episode_{i:06d}.json").write_text(json.dumps(meta))
        dt = np.arange(n) / 30
        samples = {k: np.zeros((n, 26)) for k in STATE_FIELDS}
        samples["position"][:, 10:24] = i
        np.savez(
            folder / meta["torque_file"],
            **samples,
            frame_index=np.arange(n),
            obs_count=np.arange(n) + 1,
            obs_wall_time=dt,
            state_time=dt,
            add_frame_wall_time=dt,
            dataset_timestamp=dt,
            right_arm_idx=np.arange(10, 17),
            left_arm_idx=np.arange(17, 24),
        )
    # The 4.x Hugging Face schema metadata includes the "List" feature that
    # OpenPI's pinned datasets 3.6.0 cannot parse. The Arrow data still works.
    schema = {b"huggingface": b'{"info":{"features":{"action":{"_type":"List"}}}}'}
    data = pa.Table.from_pylist(frames).replace_schema_metadata(schema)
    pq.write_table(data, root / "data/chunk-000/file-000.parquet")
    pq.write_table(pa.Table.from_pylist(records), root / "meta/episodes/chunk-000/file-000.parquet")
    return folder


def _hashes(root):
    return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


class TestFilter(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.raw = self.home / "raw"
        self.out = self.home / (PILOT + "_v21")
        self.sidecar = make_source(self.raw)

    def test_explicit_success_only(self):
        episodes = select_episodes(self.raw)
        self.assertEqual([m["episode_index"] for m in episodes], [1, 3])
        for change in (
            {"mock": None},
            {"outcome": None},
            {"outcome": "timeout"},
            {"outcome": "aborted"},
            {"outcome": "unreviewed"},
            {"success": 1},
            {"insert_hand": "right"},
            {"keys": [{"key": "q"}]},
            {"align_start_frame": 4},
            {"align_start_frame": False},
            {"robot_version": "unknown"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_episode(dict(episodes[0], **change))

    def test_key_logs_of_every_recorder_version_pass(self):
        # 12/15 data may come from either wrapper: older keys a/u/f/e/n (note), newer arrows, n and r.
        episodes = select_episodes(self.raw)
        older = [{"key": k, "wall_time": 0.0, "frame": 0} for k in "aufen1"]
        newer = [{"key": k, "wall_time": 0.0, "frame": 0} for k in ("a", "right", "n", "left", "r", "1")]
        for keys in (older, newer):
            validate_episode(dict(episodes[0], keys=keys, note=""))
        with self.assertRaises(ValueError):
            validate_episode(dict(episodes[0], keys=newer + [{"key": "q"}]))
        # A stop-key episode whose outcome was set from the video (edit_stage_meta) is accepted.
        validate_episode(dict(episodes[0], keys=newer + [{"key": "q"}], outcome_source="manual"))

    def test_corrupt_or_swapped_telemetry(self):
        first = self.sidecar / "torque/episode_000001.npz"
        last = self.sidecar / "torque/episode_000003.npz"
        first.write_bytes(last.read_bytes())
        last.write_bytes(b"oops")
        self.assertEqual(review_episodes(self.raw).approved, [])
        with self.assertRaises(ValueError):
            convert_dataset(self.raw, self.out)
        self.assertFalse(self.out.exists())

    def test_inside_metadata_survives_rename_and_is_used_for_qa_edit_and_conversion(self):
        self.sidecar.rename(self.raw / "resfit_meta")
        moved = self.raw.rename(self.home / "renamed")
        args = ["edit_stage_meta", "--source", str(moved), "--episode", "1", "--note", "reviewed"]
        with patch("sys.argv", args), patch("builtins.print"):
            edit_stage_meta.main()
        self.assertEqual(select_episodes(moved)[0]["note"], "reviewed")
        self.assertEqual(convert_dataset(moved, self.out)["accepted_ids"], [1, 3])

    def test_never_mix_internal_and_legacy_metadata(self):
        (self.raw / "resfit_meta").mkdir()
        self.assertEqual(review_episodes(self.raw).approved, [])
        explicit = select_episodes(self.raw, meta_dir=self.sidecar)
        self.assertEqual([m["episode_index"] for m in explicit], [1, 3])

    def test_non_destructive_conversion(self):
        for path in (
            self.home / PRODUCTION,
            self.home / (PRODUCTION + "_v3.0"),
            self.home / "assets",
            self.home / "raw_v3.0",
        ):
            path.mkdir(parents=True)
            (path / "sentinel").write_text("must survive")
        before = _hashes(self.home)
        report = convert_dataset(self.raw, self.out)
        self.assertEqual(
            before,
            {p: v for p, v in _hashes(self.home).items() if not p.is_relative_to(self.out)},
        )
        self.assertEqual(report["accepted_ids"], [1, 3])
        info = json.loads((self.out / "meta/info.json").read_text())
        self.assertEqual(
            (info["total_frames"], info["total_videos"], info["splits"]),
            (10, 6, {"train": "0:2"}),
        )
        stats = json.loads((self.out / "meta/stats.json").read_text())
        self.assertEqual(stats["action"]["mean"], [2.0] * 16)
        self.assertEqual(stats["action"]["std"], [1.0] * 16)
        self.assertEqual(stats["index"]["max"], [9])
        self.assertEqual(stats["episode_index"]["max"], [1])
        for i, original in enumerate((1, 3)):
            frames = pq.read_table(self.out / f"data/chunk-000/episode_{i:06d}.parquet")
            self.assertNotIn(b"huggingface", frames.schema.metadata or {})
            self.assertEqual(frames["episode_index"].to_pylist(), [i] * 5)
            self.assertEqual(frames["index"].to_pylist(), list(range(i * 5, i * 5 + 5)))
            self.assertEqual(frames["action"].to_pylist(), [[original] * 16] * 5)
            for key in CAMERAS:
                with av.open(str(self.out / f"videos/chunk-000/{key}/episode_{i:06d}.mp4")) as dec:
                    pixels = [f.to_ndarray(format="rgb24").mean() for f in dec.decode(video=0)]
                self.assertEqual(len(pixels), 5)
                np.testing.assert_allclose(pixels, 20 + original * 55, atol=3)
        with self.assertRaises(FileExistsError):
            convert_dataset(self.raw, self.out)

    def test_guards_and_incomplete_video(self):
        for path in (
            self.raw / PILOT,
            self.home / (PRODUCTION + "_v21"),
            self.sidecar / PILOT,
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                convert_dataset(self.raw, path)
        self.out.parent.mkdir(exist_ok=True)
        self.out.symlink_to(self.home / "missing")
        with self.assertRaises(FileExistsError):
            convert_dataset(self.raw, self.out)
        (self.raw / "videos/observation.images.right/chunk-000/file-000.mp4").write_bytes(b"truncated")
        target = self.home / "another" / (PILOT + "_v21")
        with self.assertRaises((ValueError, OSError)):
            convert_dataset(self.raw, target)
        self.assertFalse(target.exists())

    def test_legacy_prompt_is_rewritten_to_the_final_prompt(self):
        self.assertIn(OLD_TASK, LEGACY)
        self.assertNotEqual(OLD_TASK, TASK)
        raw = self.home / "legacy"
        make_source(raw, task=OLD_TASK)
        for i in (1, 3):
            set_task_order(raw, i, "final")
        review = review_episodes(raw)
        self.assertEqual([m["episode_index"] for m in review.approved], [1, 3])
        self.assertEqual({(m["task"], m["recorded_task"]) for m in review.approved}, {(TASK, OLD_TASK)})
        out = self.home / "other" / (PILOT + "_v21")
        report = convert_dataset(raw, out)
        self.assertEqual((report["task"], report["recorded_tasks"]), (TASK, {OLD_TASK: 2}))
        tasks = [json.loads(line) for line in (out / "meta/tasks.jsonl").read_text().splitlines()]
        self.assertEqual(tasks, [{"task_index": 0, "task": TASK}])
        episodes = [json.loads(line) for line in (out / "meta/episodes.jsonl").read_text().splitlines()]
        self.assertEqual({tuple(e["tasks"]) for e in episodes}, {(TASK,)})
        manifest = json.loads((out / "meta/resfit_selection.json").read_text())
        self.assertEqual(manifest["recorded_tasks"], {OLD_TASK: 2})
        self.assertEqual(manifest["episodes"]["1"]["prompt"], "unified to task_prompt")

    def test_legacy_prompt_needs_the_recorded_order(self):
        raw = self.home / "mixed"
        make_source(raw, task=OLD_TASK)
        undeclared = review_episodes(raw)
        self.assertEqual(undeclared.approved, [])
        self.assertIn("--task-order", undeclared.excluded[1])
        set_task_order(raw, 1, "final")
        set_task_order(raw, 3, "legacy")
        review = review_episodes(raw)
        self.assertEqual([m["episode_index"] for m in review.approved], [1])
        self.assertIn("old task order", review.excluded[3])
        report = review.summary()["episodes"]
        self.assertEqual(
            (report[1]["status"], report[1]["task_order"], report[1]["prompt"]),
            ("accepted", "final", "unified to task_prompt"),
        )
        self.assertEqual((report[3]["status"], report[3]["task_order"]), ("excluded", "legacy"))
        self.assertEqual(set(report), {0, 1, 2, 3})
        self.assertTrue(all("reason" in report[i] for i in (0, 2, 3)))

    def test_explicit_legacy_order_overrides_final_prompt(self):
        set_task_order(self.raw, 1, "legacy")
        result = review_episodes(self.raw)
        self.assertIn("conflicts with final prompt", result.excluded[1])
        self.assertEqual([m["episode_index"] for m in result.approved], [3])

    def test_recording_ids_require_an_unambiguous_split(self):
        custom = {"team/vlarl", "team/vlarl_3"}
        self.assertEqual(recording_repo(custom, PILOT), PILOT)
        self.assertEqual(recording_repo({"team/other"}), "team/other")
        for ids, target in ((custom, None), (custom, "team/train"), ({PILOT, PRODUCTION}, PILOT),
                            ({PILOT}, PRODUCTION), ({PRODUCTION}, PILOT), ({""}, PILOT)):
            with self.subTest(ids=ids, target=target), self.assertRaises(ValueError):
                recording_repo(ids, target)

    def test_mixed_prompts_preserve_source_and_reindex_the_single_output_task(self):
        info_path = self.raw / "meta/info.json"
        info_path.write_text(json.dumps(dict(json.loads(info_path.read_text()), total_tasks=2)))
        tasks = pa.table({"task": [TASK, OLD_TASK], "task_index": [0, 1]})
        pq.write_table(tasks, self.raw / "meta/tasks.parquet")
        for part in ("meta/episodes", "data"):
            path = self.raw / part / "chunk-000/file-000.parquet"
            rows = pq.read_table(path).to_pylist()
            for row in rows:
                if row["episode_index"] == 3:
                    row.update({"tasks": [OLD_TASK]} if part == "meta/episodes" else {"task_index": 1})
            pq.write_table(pa.Table.from_pylist(rows), path)
        path = self.sidecar / "episodes/episode_000003.json"
        meta = dict(json.loads(path.read_text()), task=OLD_TASK, task_order="final",
                    source_episode_index=0, source_dataset_root="/recordings/previous", source_repo_id="team/vlarl")
        path.write_text(json.dumps(meta))
        before = _hashes(self.raw) | _hashes(self.sidecar)
        result = convert_dataset(self.raw, self.out)
        self.assertEqual(result["accepted_ids"], [1, 3])
        old = result["mapping"][1]
        self.assertEqual((old["recording_session"], old["recording_repo_id"], old["recording_episode"]),
                         ("previous", "team/vlarl", 0))
        frames = pq.read_table(self.out / "data/chunk-000/episode_000001.parquet")
        self.assertEqual(frames["task_index"].to_pylist(), [0] * 5)
        self.assertEqual(json.loads((self.out / "meta/info.json").read_text())["total_tasks"], 1)
        self.assertEqual(before, _hashes(self.raw) | _hashes(self.sidecar))

    def test_unknown_prompt_is_excluded(self):
        raw = self.home / "unknown"
        make_source(raw, task="insert the connector")
        review = review_episodes(raw)
        self.assertEqual(review.approved, [])
        self.assertIn("task prompt", review.excluded[1])

    def test_openpi_guard(self):
        path = Path(__file__).resolve().parents[2] / "rby1-openpi/src/openpi/training/connector_dataset.py"
        spec = importlib.util.spec_from_file_location("connector_dataset", path)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        for path in (self.sidecar / "episodes").glob("*.json"):
            path.write_text(json.dumps(dict(json.loads(path.read_text()), repo_id="team/vlarl_3")))
        report = convert_dataset(self.raw, self.out)
        self.assertEqual(report["recording_repo_ids"], ["team/vlarl_3"])
        self.assertEqual(report["source_repo_id"], PILOT)
        with patch.dict("os.environ", HF_LEROBOT_HOME=str(self.home)):
            self.assertEqual(guard.verify_dataset(PILOT + "_v21"), 10)
            with self.assertRaises(FileNotFoundError):
                guard.verify_dataset(PRODUCTION + "_v21")
            (self.out / "data/chunk-000/episode_000001.parquet").write_bytes(b"tamper")
            with self.assertRaises(ValueError):
                guard.verify_dataset(PILOT + "_v21")
