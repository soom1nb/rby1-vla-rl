"""Local Hub double. Exercise real CommitOperationAdd, LeRobot files, QA and conversion."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
from huggingface_hub.utils import filter_repo_objects

from rby1_resfit.data import hub_sessions as hub
from rby1_resfit.data.qa_episodes import review_episodes
from rby1_resfit.tests.test_filter import TASK, make_source
from third_party.lerobot_conversion.convert_v3_to_v2 import convert_dataset

REPO = "team/recordings"


class HubTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.remote = self.home / "remote"
        self.remote.mkdir()
        self.raw = self.home / "vlarl_20261216_095800"
        self.out = self.home / "downloaded"
        self.side = make_source(self.raw)
        (self.raw / "meta/stats.json").write_text("{}")
        pq.write_table(pa.table({"task": [TASK], "task_index": [0]}), self.raw / "meta/tasks.parquet")
        self.private = True
        self.sha = "1" * 40
        mock = patch.object(hub, "HfApi", autospec=True)
        self.addCleanup(mock.stop)
        self.api = mock.start().return_value
        self.api.repo_info.side_effect = self.info
        self.api.create_commit.side_effect = self.commit
        self.api.snapshot_download.side_effect = self.snapshot
        self.api.hf_hub_download.side_effect = self.fetch
        self.api.list_repo_refs.return_value.tags = []

    def info(self, repo_id, *, repo_type, revision=None, files_metadata=False):
        self.assertEqual((repo_id, repo_type), (REPO, "dataset"))
        if revision is not None:
            self.assertEqual(revision, self.sha)
            self.assertTrue(files_metadata)
        siblings = [
            SimpleNamespace(rfilename=p.relative_to(self.remote).as_posix(), lfs=None)
            for p in self.remote.rglob("*")
            if p.is_file()
        ]
        return SimpleNamespace(sha=self.sha, private=self.private, siblings=siblings)

    def commit(self, repo_id, *, repo_type, operations, commit_message, parent_commit):
        self.assertEqual((repo_id, repo_type, parent_commit), (REPO, "dataset", self.sha))
        for op in operations:
            p = self.remote / op.path_in_repo
            p.parent.mkdir(parents=True, exist_ok=True)
            with op.as_file() as source:
                p.write_bytes(source.read())
        self.sha = f"{int(self.sha) + 1:040d}"
        return SimpleNamespace(oid=self.sha)

    def fetch(self, repo_id, filename, *, repo_type, revision):
        self.assertEqual((repo_id, repo_type, revision), (REPO, "dataset", self.sha))
        return str(self.remote / filename)

    def snapshot(self, repo_id, *, repo_type, revision, allow_patterns, local_dir):
        self.assertEqual(revision, self.sha)
        paths = [entry.rfilename for entry in self.info(repo_id, repo_type=repo_type).siblings]
        for name in filter_repo_objects(paths, allow_patterns=allow_patterns):
            p = Path(local_dir) / name
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.remote / name, p)

    def test_legacy_and_new_sessions_round_trip_and_feed_qa_and_conversion(self):
        ep = self.side / "episodes/episode_000001.json"
        original = dict(json.loads(ep.read_text()), dataset_root="/home/user/pc/recording", note="private")
        ep.write_text(json.dumps(original))
        (self.raw / "meta/private.json").write_text("private")
        (self.raw / "robot.local.yaml").write_text("private")
        (self.side / "local.txt").write_text("private")
        (self.remote / "README.md").write_text("---\nlicense: mit\n---\nKeep this\n")
        (self.remote / "old.txt").write_text("untouched")
        hub.upload_session(self.raw, REPO, tags=["pilot"], layout="sessions")
        self.api.create_repo.assert_called_with(REPO, repo_type="dataset", private=True, exist_ok=True)
        self.assertEqual(json.loads(ep.read_text()), original)
        self.assertIn("Keep this", (self.remote / "README.md").read_text())
        self.assertNotIn("visualize_dataset?", (self.remote / "README.md").read_text())
        self.assertIn("pilot", (self.remote / "README.md").read_text())
        self.side.rename(self.raw / "resfit_meta")
        hub.upload_session(self.raw, REPO, session="second")
        self.assertEqual((self.remote / "old.txt").read_text(), "untouched")
        (dest,) = hub.download_sessions(REPO, self.out, self.raw.name)
        self.assertFalse((self.out / "second").exists())
        self.assertEqual(
            {p.name for p in dest.iterdir()}, {"data", "meta", "videos", "resfit_meta", "session.json"}
        )
        self.assertFalse((dest / "meta/private.json").exists())
        self.assertFalse((dest / "resfit_meta/local.txt").exists())
        got = json.loads((dest / "resfit_meta/episodes" / ep.name).read_text())
        self.assertEqual(got, dict(original, dataset_root="recording", note=""))
        self.assertEqual(review_episodes(dest).summary()["accepted_ids"], [1, 3])
        target = self.home / "local/rby1_connector_pilot_v21"
        convert_dataset(dest, target)
        self.assertEqual(json.loads((target / "meta/info.json").read_text())["total_episodes"], 2)
        self.assertEqual(hub.download_sessions(REPO, self.out), [self.out / "second", dest])
        self.assertEqual(self.api.snapshot_download.call_count, 2)

    def test_mock_recorder_uploads_on_exit_and_extends_same_hub_session_on_resume(self):
        import io
        from contextlib import redirect_stdout

        from rby1_resfit.data.record_with_stages import main as record

        root = self.home / "one"
        args = [
            "--mock",
            "--play_sounds=false",
            f"--dataset.repo_id={REPO}",
            f"--dataset.root={root}",
            "--dataset.no_stamp=true",
            "--dataset.num_episodes=1",
            "--dataset.episode_time_s=0.4",
            "--dataset.rgb_encoder.vcodec=h264",
            "--dataset.push_to_hub=true",
        ]
        with patch("sys.stdin", io.StringIO()), redirect_stdout(io.StringIO()):
            record(args)
            self.api.list_repo_refs.return_value.tags = [SimpleNamespace(name="v3.0", target_commit=self.sha)]
            record(args + ["--resume=true"])
        self.assertEqual(self.api.create_commit.call_count, 2)
        self.api.delete_tag.assert_called_once_with(REPO, repo_type="dataset", tag="v3.0")
        self.api.create_tag.assert_called_with(REPO, repo_type="dataset", tag="v3.0", revision=self.sha)
        (dest,) = hub.download_sessions(REPO, self.out)
        self.assertEqual(dest.name, "one")
        self.assertEqual(json.loads((dest / hub.ROOT_MANIFEST).read_text())["episodes"], 2)
        self.assertTrue((self.remote / "meta/info.json").is_file())
        self.assertFalse((self.remote / "sessions").exists())
        self.assertTrue((dest / "resfit_meta/torque/episode_000001.npz").exists())
        self.assertTrue((dest / "resfit_meta/episodes/episode_000000.json").exists())

    def test_conflict_retry_and_explicit_new_name(self):
        first = hub.upload_session(self.raw, REPO, layout="sessions")
        self.assertEqual(hub.upload_session(self.raw, REPO, layout="sessions"), first)
        self.assertEqual(self.api.create_commit.call_count, 1)
        ep = self.side / "episodes/episode_000003.json"
        ep.write_text(json.dumps(dict(json.loads(ep.read_text()), start_wall_time=123)))
        with self.assertRaises(FileExistsError):
            hub.upload_session(self.raw, REPO, layout="sessions")
        hub.upload_session(self.raw, REPO, session="another")
        self.assertEqual(self.api.create_commit.call_count, 2)
        with self.assertRaises(ValueError):
            hub.upload_session(self.raw, REPO, session="../outside")

    def test_corrupt_download_and_existing_local_session_are_never_published_or_overwritten(self):
        hub.upload_session(self.raw, REPO, layout="sessions")
        (self.remote / "sessions" / self.raw.name / "resfit_meta/torque/episode_000000.npz").write_bytes(
            b"bad"
        )
        with self.assertRaisesRegex(ValueError, "Checksum"):
            hub.download_sessions(REPO, self.out)
        self.assertFalse((self.out / self.raw.name).exists())
        local = self.out / self.raw.name
        local.mkdir()
        (local / "data.txt").write_text("original")
        with self.assertRaises(FileExistsError):
            hub.download_sessions(REPO, self.out)
        self.assertEqual((local / "data.txt").read_text(), "original")

    def test_flat_round_trip_and_no_unrelated_files(self):
        (self.remote / ".gitattributes").write_text("keep")
        (self.raw / "personal.yaml").write_text("do not publish")
        (self.raw / "session.json").write_text("previous download")
        revision = hub.upload_session(self.raw, REPO, tags=["pilot"])
        self.assertEqual({p.name for p in self.remote.iterdir()},
                         {"data", "meta", "videos", "resfit_meta", "README.md", ".gitattributes"})
        card = hub.DatasetCard((self.remote / "README.md").read_text())
        self.assertEqual(card.data.configs[0]["data_files"], "data/*/*.parquet")
        self.assertEqual(card.data.tags, ["LeRobot", "pilot"])
        link = f"https://huggingface.co/spaces/lerobot/visualize_dataset?path=/{REPO}/episode_0"
        self.assertIn("[![Visualize Dataset]", card.text)
        self.assertIn(f"]({link})", card.text)
        updated = hub._card(self.api, REPO, revision, {"README.md"}, ["pilot"], True).decode()
        self.assertEqual(updated.count(link), 1)
        self.api.create_tag.assert_called_once_with(REPO, repo_type="dataset", tag="v3.0", revision=revision)
        self.api.list_repo_refs.return_value.tags = [SimpleNamespace(name="v3.0", target_commit=revision)]
        self.assertEqual(hub.upload_session(self.raw, REPO), revision)
        self.assertEqual(self.api.create_commit.call_count, 1)
        self.api.delete_tag.assert_not_called()
        with self.assertRaises(FileExistsError):
            hub.upload_session(self.raw, REPO, layout="sessions")
        (dest,) = hub.download_sessions(REPO, self.out)
        self.assertTrue((dest / hub.ROOT_MANIFEST).is_file())
        self.assertEqual(review_episodes(dest).summary()["accepted_ids"], [1, 3])
        self.assertEqual(hub.download_sessions(REPO, self.out, self.raw.name), [dest])
        (dest / "resfit_meta/torque/episode_000000.npz").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "Checksum"):
            hub.download_sessions(REPO, self.out)

    def test_root_protects_existing_archive_and_unmanaged_dataset(self):
        hub.upload_session(self.raw, REPO, layout="sessions")
        with self.assertRaisesRegex(FileExistsError, "sessions"):
            hub.upload_session(self.raw, REPO)
        shutil.rmtree(self.remote / "sessions")
        (self.remote / "meta").mkdir()
        (self.remote / "meta/info.json").write_text("other dataset")
        with self.assertRaises(FileExistsError):
            hub.upload_session(self.raw, REPO)
        self.assertEqual(self.api.create_commit.call_count, 1)

    def test_recording_hub_id_uses_local_time_and_does_not_double_stamp_on_resume(self):
        from rby1_resfit.data.record_with_stages import hub_destination

        stamp = "_20261216_095800"
        self.assertEqual(hub_destination(REPO, "root", stamp, self.raw, False, False), REPO + stamp)
        self.assertEqual(hub_destination(REPO, "root", "", self.raw, True, False), REPO + stamp)
        self.assertEqual(hub_destination(REPO + stamp, "root", "", self.raw, True, False), REPO + stamp)
        self.assertEqual(hub_destination(REPO, "root", "", self.raw, False, True), REPO)
        self.assertEqual(hub_destination(REPO, "sessions", stamp, self.raw, False, False), REPO)

    def test_public_upload_requires_explicit_override(self):
        self.private = False
        with self.assertRaises(PermissionError):
            hub.upload_session(self.raw, REPO)
        self.api.create_commit.assert_not_called()
        hub.upload_session(self.raw, REPO, private=False)
        self.api.create_repo.assert_called_with(REPO, repo_type="dataset", private=False, exist_ok=True)

    def test_public_stamped_recording_matches_local_session_and_visualizer(self):
        import io
        from contextlib import redirect_stdout

        from rby1_resfit.data.record_with_stages import main as record

        self.private = False
        base = self.home / "capture"
        log = io.StringIO()
        with (
            patch("sys.stdin", io.StringIO()),
            patch("rby1_resfit.data.record_with_stages.session_suffix", return_value="_20261216_095800"),
            patch(__name__ + ".REPO", "team/capture_20261216_095800"),
            redirect_stdout(log),
        ):
            record([
                "--mock", "--play_sounds=false", "--dataset.repo_id=team/capture",
                f"--dataset.root={base}", "--dataset.num_episodes=1", "--dataset.episode_time_s=0.4",
                "--dataset.rgb_encoder.vcodec=h264", "--dataset.push_to_hub=true", "--dataset.private=false",
            ])
            self.api.create_repo.assert_called_once_with(REPO, repo_type="dataset", private=False, exist_ok=True)
            self.assertIn(hub.visualizer_url(REPO), log.getvalue())
            self.assertIn(hub.visualizer_url(REPO), (self.remote / "README.md").read_text())
        session = json.loads((self.remote / hub.ROOT_MANIFEST).read_text())
        self.assertEqual(session["session"], "capture_20261216_095800")
        self.assertTrue((self.home / session["session"] / "meta/info.json").is_file())
        self.assertFalse((self.remote / "sessions").exists())
        meta = json.loads((self.remote / "resfit_meta/episodes/episode_000000.json").read_text())
        self.assertEqual((meta["repo_id"], meta["task"]), ("team/capture", TASK))
        self.assertIn("right wrist camera", TASK)

    def test_manual_owner_preserves_folder_name_and_does_not_load_a_robot(self):
        target = "testuser/" + self.raw.name
        with (
            patch(__name__ + ".REPO", target),
            patch.object(sys, "argv", ["hub_sessions", "upload", "--source", str(self.raw), "--owner", "testuser"]),
        ):
            hub.main()
        self.api.create_repo.assert_called_once_with(target, repo_type="dataset", private=True, exist_ok=True)
        self.assertIn(hub.visualizer_url(target), (self.remote / "README.md").read_text())

    def test_stale_task_table_is_refused_before_publication(self):
        pq.write_table(pa.table({"task": ["wrong"], "task_index": [0]}), self.raw / "meta/tasks.parquet")
        with self.assertRaisesRegex(ValueError, "resfit_meta disagree"):
            hub.upload_session(self.raw, REPO)
        self.api.create_repo.assert_not_called()

    def test_remote_file_missing_or_corrupt_does_not_report_success(self):
        remote_file = SimpleNamespace(rfilename="videos/file.mp4", lfs=SimpleNamespace(sha256="wrong"))
        files = [SimpleNamespace(rfilename=s, lfs=None) for s in [hub.ROOT_MANIFEST, "README.md"]]
        self.api.repo_info.side_effect = None
        self.api.repo_info.return_value = SimpleNamespace(sha=self.sha, siblings=files)
        with self.assertRaisesRegex(RuntimeError, "Missing"):
            hub._verify_root_upload(self.api, REPO, self.sha, {"videos/file.mp4": "correct"})
        files.append(remote_file)
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            hub._verify_root_upload(self.api, REPO, self.sha, {"videos/file.mp4": "correct"})

    def test_missing_or_symlinked_telemetry_is_rejected_before_connecting(self):
        lost = self.side / "torque/episode_000002.npz"
        lost.rename(self.home / "external.npz")
        with self.assertRaises(FileNotFoundError):
            hub.upload_session(self.raw, REPO)
        lost.symlink_to(self.home / "external.npz")
        with self.assertRaises(ValueError):
            hub.upload_session(self.raw, REPO)
        self.api.create_repo.assert_not_called()

    def test_can_append_only_when_old_episode_metadata_and_samples_match(self):
        key = "resfit_meta/episodes/episode_000000.json"
        old = {"episodes": 1, "sha256": {key: "a", "meta/info.json": "old"}}
        new = {"episodes": 2, "sha256": {key: "a", "meta/info.json": "new"}}
        names = set(old["sha256"]) | {"session.json"}
        hub._check_append(old, new, names)
        new["sha256"][key] = "changed"
        with self.assertRaises(FileExistsError):
            hub._check_append(old, new, names)
