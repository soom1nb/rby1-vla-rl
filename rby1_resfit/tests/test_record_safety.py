"""Regression tests for recording guardrails, final outcomes and pilot screening."""

from __future__ import annotations

import io
import json
import sys
import time
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import yaml

from rby1_resfit.data import edit_stage_meta
from rby1_resfit.data import record_with_stages as stages
from rby1_resfit.data.stage_recorder import STATE_FIELDS, StageRecorder
from rby1_resfit.data.validate_samples import validate_samples
from rby1_resfit.tools import setup_cameras
from rby1_resfit.tools.pilot_report import ee_speed, force


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.cfg = yaml.safe_load(stages.DEFAULT_CONFIG.read_text())
        self.valid = [
            "--stage.mode=full",
            "--stage.mock=true",
            "--robot.type=rby1",
            "--teleop.type=rby1_leader_arm",
            "--dataset.repo_id=local/resfit_mock",
            "--dataset.push_to_hub=false",
            "--dataset.fps=30",
            "--dataset.single_task=" + self.cfg["task_prompt"],
        ]

    def test_short_form_inherits_the_same_config_and_rejects_conflicts(self):
        for i, camera in enumerate(self.cfg["cameras"].values()):
            camera["serial"] = str(123456 + i)
        argv = ["--real", "--dataset.repo_id=team/vlarl", "--dataset.num_episodes", "3"]
        stage, args = stages.split_args(argv)
        self.assertFalse(stages.validate_options(stage, args, self.cfg))
        self.assertEqual(stage["mode"], "full")
        for key, value in {
            "robot.type": "rby1", "robot.address": self.cfg["robot"]["address"],
            "teleop.type": "rby1_leader_arm", "dataset.single_task": self.cfg["task_prompt"],
            "dataset.fps": "30", "dataset.num_episodes": "3",
        }.items():
            self.assertEqual(stages.arg_value(args, "--" + key), value)
        # Hub upload and visibility stay LeRobot's own defaults (push_to_hub=true, private=None).
        self.assertIsNone(stages.arg_value(args, "--dataset.push_to_hub"))
        self.assertIsNone(stages.arg_value(args, "--dataset.private"))
        for field in ("--robot.acceleration_limit_scale=60", "--robot.wrist_velocity_limit_scale=20",
                      "--robot.use_impedance=true", "--robot.normal_min_time=0.01", "--robot.action_mode=ee",
                      "--robot.ee_hold_time=600", "--robot.ee_reset_position_threshold=1"):
            with self.subTest(field=field), self.assertRaisesRegex(SystemExit, "안전 한계"):
                stages.validate_options(*stages.split_args(argv + [field]), self.cfg)
            mock_argv = ["--mock"] + argv[1:] + [field]
            stages.validate_options(*stages.split_args(mock_argv), self.cfg)
        for flag in ("--mock", "--stage.mock=false", "--stage.confirm_real=true", "--robot.config_path=x.yaml",
                     "--dataset.fps=0", "--dataset.push_to_hub=treu", "--dataset.num_episodes=5"):
            with self.subTest(flag=flag), self.assertRaises(SystemExit):
                stages.validate_options(*stages.split_args(argv + [flag]), self.cfg)
        with self.assertRaises(SystemExit):
            stages.validate_options(*stages.split_args(argv[1:]), self.cfg)

    def test_fail_closed_before_importing_hardware(self):
        for replacement in (
            [],
            ["--stage.mock=treu"],
            ["--stage.mok=true"],
            ["--stage.mock=false"],
            ["--stage.mock=true", "--stage.mock=false"],
            ["--stage.mock"],
        ):
            with self.subTest(replacement=replacement), self.assertRaises(SystemExit):
                stages.main(self.valid[:1] + replacement + self.valid[2:])
        for option in (
            "--stage.cameras=cli",
            "--stage.hub_layout=root",  # removed: uploads are LeRobot's push_to_hub
            "--stage.confirm_real=true",
            "--config_path=override.yaml",
            "--stage.mode=align_only",
            "--stage.cameras=",
            "--dataset.push_to_hub=true",  # duplicate of explicit false in self.valid
        ):
            with self.subTest(option=option), self.assertRaises(SystemExit):
                stages.main(self.valid + [option])
        for i, override in (
            (4, "--dataset.repo_id=local/rby1_connector_pilot"),
            (4, "--dataset.repo_id=local/rby1_connector_insertion_20261217_120000"),
            (5, "--dataset.push_to_hub=typo"),
            (6, "--dataset.fps=-1"),
        ):
            with self.subTest(override=override), self.assertRaises(SystemExit):
                stages.main(self.valid[:i] + [override] + self.valid[i + 1 :])

    def test_native_parser_and_sidecar_receive_the_same_overrides(self):
        import lerobot.scripts.lerobot_record as lr

        cameras = {"one": {"type": "intelrealsense", "serial_number_or_name": "123",
                           "height": 480, "width": 640, "fps": 30}}
        with (
            TemporaryDirectory() as tmp,
            patch.object(stages, "install_hooks") as hooks,
            patch.object(lr, "record") as record,
            patch("sys.stdin", io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            base = ["--mock", "--dataset.repo_id=team/trial", f"--dataset.root={tmp}/raw"]
            stages.main(base)
            defaults = record.call_args.args[0]
            self.assertEqual(defaults.dataset.fps, 30)
            self.assertTrue(defaults.dataset.push_to_hub)
            self.assertIsNone(defaults.dataset.private)
            self.assertEqual(defaults.dataset.single_task, self.cfg["task_prompt"])
            self.assertTrue(defaults.play_sounds)
            self.assertEqual((defaults.dataset.num_episodes, defaults.dataset.episode_time_s), (50, 60))
            # LeRobot's session tag on the ID itself (pushed there) and on the folder; resfit_meta keeps the name.
            stamp = defaults.dataset.repo_id.removeprefix("team/trial")
            self.assertRegex(stamp, r"^_\d{8}_\d{6}$")
            self.assertTrue(defaults.dataset.no_stamp)
            self.assertEqual(defaults.dataset.root, Path(tmp).resolve() / ("raw" + stamp))
            extra = hooks.call_args.args[1].extra_meta
            self.assertEqual((extra["repo_id"], extra["dataset_root"]), ("team/trial", "raw" + stamp))
            stages.main(base + [
                "--stage.mode=align_only", "--stage.cameras=cli", "--robot.cameras=" + json.dumps(cameras),
                "--robot.address=other:123", "--robot.id=alpha", "--teleop.id=beta",
                "--robot.use_left_arm=false", "--dataset.fps", "15", "--dataset.single_task=한글: left #1",
                "--dataset.no_stamp=true", "--dataset.num_episodes=7", "--dataset.episode_time_s=42",
                "--dataset.reset_time_s=0", "--dataset.push_to_hub=true", "--dataset.private=true",
                "--dataset.tags=[trial]", "--dataset.vcodec=h264", "--play_sounds=false",
                "--display_data=true", "--display_mode=foxglove", "--dataset.streaming_encoding=true",
            ])
            c = record.call_args.args[0]
            r = hooks.call_args.args[1]
            self.assertEqual((c.robot.address, c.robot.id, c.teleop.id), ("other:123", "alpha", "beta"))
            self.assertFalse(c.robot.use_left_arm)
            self.assertEqual(list(c.robot.cameras), ["one"])
            self.assertEqual((c.dataset.root, c.dataset.repo_id), (Path(tmp).resolve() / "raw", "team/trial"))
            self.assertEqual((r.mode, r.fps, r.task), ("align_only", 15, "한글: left #1"))
            self.assertEqual((r.fps, r.task), (c.dataset.fps, c.dataset.single_task))
            self.assertEqual((c.dataset.num_episodes, c.dataset.episode_time_s, c.dataset.reset_time_s), (7, 42, 0))
            self.assertTrue(c.dataset.push_to_hub and c.dataset.private and c.dataset.streaming_encoding)
            self.assertEqual((c.dataset.tags, c.dataset.rgb_encoder.vcodec), (["trial"], "h264"))
            self.assertFalse(c.play_sounds)
            self.assertTrue(c.display_data)
            self.assertEqual(c.display_mode, "foxglove")
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                stages.main(base + ["--dataset.push_to_hu=true"])
            self.assertEqual(record.call_count, 2)

    def test_real_and_mock_read_robot_yaml_even_with_a_stale_local_file(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "robot.yaml"
            for i, name in enumerate(("front", "left", "right")):
                self.cfg["cameras"][name]["serial"] = str(123456 + i)
            path.write_text(yaml.safe_dump(self.cfg))
            with patch.object(stages, "DEFAULT_CONFIG", path):
                for mode in ("--real", "--mock"):
                    stage, args = stages.split_args([mode, "--dataset.repo_id=team/trial"])
                    self.assertEqual(stages.load_config(stage, args), self.cfg)
                    local = path.with_name("robot.local.yaml")
                    local.write_text("invalid: [")
                    cfg = stages.load_config(stage, args)
                    self.assertEqual(cfg, self.cfg)
                    stages.validate_options(stage, args, cfg)
                    cameras = json.loads(stages.arg_value(args, "--robot.cameras"))
                    self.assertEqual(cameras["front"]["serial_number_or_name"], "123456")
                    with self.assertRaises(SystemExit):
                        stages.load_config({"config": str(path.with_name("missing.yaml"))}, [])
                    local.unlink()

    def test_setup_cameras_updates_only_serials_and_preserves_old_file(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "robot.yaml"
            before = stages.DEFAULT_CONFIG.read_text() + "\n# keep me\ninitial_pose: [1, 2, 3]\n"
            path.write_text(before)
            local = path.with_name("robot.local.yaml")
            serials = {"front": "00123", "left": "00456", "right": "00789"}
            previous = {"cameras": {k: {"serial": v} for k, v in serials.items()}, "task_prompt": "stale"}
            local.write_text(yaml.safe_dump(previous))
            with (
                patch.object(setup_cameras, "DEFAULT_CONFIG", path),
                patch.object(sys, "argv", ["setup_cameras", "--from-config", str(local)]),
            ):
                setup_cameras.main()
            expected = yaml.safe_load(before)
            for k, v in serials.items():
                expected["cameras"][k]["serial"] = v
            self.assertEqual(yaml.safe_load(path.read_text()), expected)
            self.assertIn("# keep me", path.read_text())
            self.assertEqual(yaml.safe_load(local.read_text()), previous)

    def test_camera_setup_validates_before_writing_robot_yaml(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "robot.yaml"
            original = stages.DEFAULT_CONFIG.read_bytes()
            path.write_bytes(original)
            serials = {"front": "00123", "left": "00456", "right": "00789"}
            with patch.object(setup_cameras, "DEFAULT_CONFIG", path):
                with self.assertRaises(ValueError):
                    setup_cameras.save_mapping(path, serials, ["00123"])
                with self.assertRaises(SystemExit):
                    setup_cameras.save_mapping(path, dict(serials, right="00123"), serials.values())
                self.assertEqual(path.read_bytes(), original)
                setup_cameras.save_mapping(path, serials, serials.values())
                self.assertEqual(yaml.safe_load(path.read_text())["cameras"]["left"]["serial"], "00456")
                self.assertFalse(path.with_name("robot.local.yaml").exists())

    def test_real_cli_overrides_without_a_local_yaml_require_no_connection_to_parse(self):
        with TemporaryDirectory() as tmp:
            fallback = Path(tmp) / "robot.yaml"
            fallback.write_text(stages.DEFAULT_CONFIG.read_text())
            stage, args = stages.split_args([
                "--real", "--dataset.repo_id=team/trial", "--robot.address=another:50051",
                "--robot.cameras={}", "--dataset.single_task=custom", "--dataset.fps=24",
                "--dataset.push_to_hub=true", "--play_sounds=true",
            ])
            with patch.object(stages, "DEFAULT_CONFIG", fallback):
                cfg = stages.load_config(stage, args)
                self.assertFalse(stages.validate_options(stage, args, cfg))
            for key, expected in {
                "robot.address": "another:50051", "robot.cameras": "{}", "dataset.single_task": "custom",
                "dataset.fps": "24", "dataset.push_to_hub": "true", "play_sounds": "true",
            }.items():
                self.assertEqual([a for a in args if a.startswith(f"--{key}=")], [f"--{key}={expected}"])

    def test_lerobot_push_and_resume_keep_each_task_and_frame_clock(self):
        import lerobot.scripts.lerobot_record as lr

        camera = {"one": {"type": "intelrealsense", "serial_number_or_name": "123",
                          "height": 60, "width": 80, "fps": 30}}
        with (
            TemporaryDirectory() as tmp,
            patch.object(lr.LeRobotDataset, "push_to_hub", autospec=True) as push,
            patch.object(lr, "log_say", side_effect=OSError("speech unavailable")), redirect_stderr(io.StringIO()),
            patch("sys.stdin", io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            root = Path(tmp) / "local #1"
            base = ["--mock", "--dataset.repo_id=team/capture", f"--dataset.root={root}",
                    "--dataset.no_stamp=true", "--dataset.fps=15", "--dataset.num_episodes=1",
                    "--dataset.episode_time_s=0.4", "--dataset.rgb_encoder.vcodec=h264",
                    "--robot.cameras=" + json.dumps(camera)]
            # LeRobot's own upload at the end, with its default visibility; resfit_meta/ is inside the folder.
            stages.main(base + ["--dataset.single_task=pick: left #1"])
            push.assert_called_once()
            self.assertEqual(push.call_args.kwargs, {"tags": None, "private": None})
            pushed = push.call_args.args[0]
            self.assertEqual((pushed.repo_id, Path(pushed.root).resolve()), ("team/capture", root.resolve()))
            stages.main(base + ["--dataset.single_task=second", "--resume=true", "--dataset.push_to_hub=false"])
            push.assert_called_once()
            self.assertTrue(any((root / "videos").rglob("*.mp4")))
            info = json.loads((root / "meta/info.json").read_text())
            self.assertEqual((info["fps"], info["total_episodes"], info["total_tasks"]), (15, 2, 2))
            meta = root / "resfit_meta"
            self.assertFalse(root.with_name(root.name + "_resfit_meta").exists())
            for i, prompt in enumerate(("pick: left #1", "second")):
                ep = json.loads((meta / f"episodes/episode_{i:06d}.json").read_text())
                self.assertEqual((ep["fps"], ep["task"], ep["dataset_root"]), (15, prompt, "local #1"))
                with np.load(meta / ep["torque_file"]) as samples:
                    np.testing.assert_allclose(samples["dataset_timestamp"], np.arange(ep["num_frames"]) / 15)
            wrong_fps = ["--dataset.fps=30" if arg.startswith("--dataset.fps=") else arg for arg in base]
            with self.assertRaisesRegex(SystemExit, "15 Hz"):
                stages.main(wrong_fps + ["--resume=true"])
            push.assert_called_once()

    def test_record_resume_and_merge_across_layouts(self):
        from rby1_resfit.data.merge_sessions import merge

        with TemporaryDirectory() as tmp, patch("sys.stdin", io.StringIO()), redirect_stdout(io.StringIO()):
            base = Path(tmp)
            opts = ["--mock", "--play_sounds=false", "--dataset.repo_id=team/trial", "--dataset.no_stamp=true",
                    "--dataset.num_episodes=1", "--dataset.episode_time_s=0.5",
                    "--dataset.rgb_encoder.vcodec=h264", "--dataset.push_to_hub=false"]
            old, new, merged = base / "old", base / "new", base / "merged"
            stages.main(opts + [f"--dataset.root={old}"])
            (old / "resfit_meta").rename(base / "old_resfit_meta")
            stages.main(opts + [f"--dataset.root={old}", "--resume=true"])
            self.assertFalse((old / "resfit_meta").exists())
            self.assertTrue((base / "old_resfit_meta/episodes/episode_000001.json").is_file())
            stages.main(opts + [f"--dataset.root={new}"])
            result = merge([old, new], merged)
            self.assertEqual(result["total_episodes"], 3)
            self.assertEqual(result["meta_dir"], str(merged / "resfit_meta"))
            self.assertFalse((base / "merged_resfit_meta").exists())
            for i, source in enumerate((old, old, new)):
                meta = json.loads((merged / f"resfit_meta/episodes/episode_{i:06d}.json").read_text())
                self.assertEqual((meta["episode_index"], meta["source_dataset_root"]), (i, source.name))
                self.assertEqual(meta["dataset_root"], "merged")
                self.assertTrue((merged / "resfit_meta" / meta["torque_file"]).is_file())

    def test_other_registered_robot_and_teleop_keep_their_own_config(self):
        # Only parse arguments. Never construct or connect a physical device.
        import draccus
        from lerobot.scripts.lerobot_record import RecordConfig

        stage, args = stages.split_args([
            "--real", "--dataset.repo_id=team/other", "--robot.type=so101_follower", "--robot.port=/virtual/a",
            "--teleop.type=so101_leader", "--teleop.port=/virtual/b",
        ])
        stages.validate_options(stage, args, self.cfg)
        self.assertIsNone(stages.arg_value(args, "--robot.address"))
        self.assertIsNone(stages.arg_value(args, "--robot.cameras"))
        parsed = draccus.parse(config_class=RecordConfig, args=args)
        self.assertEqual((parsed.robot.port, parsed.teleop.port), ("/virtual/a", "/virtual/b"))

    def test_known_old_yaml_can_provide_cameras_without_rewriting_it(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            path = Path(tmp) / "robot.local.yaml"
            old = dict(self.cfg, task_prompt=self.cfg["legacy_task_prompts"][0])
            old["cameras"]["front"]["serial"] = "123456"
            path.write_text(yaml.safe_dump(old))
            cfg = stages.load_config({"config": str(path)}, [])
            self.assertEqual(cfg["task_prompt"], self.cfg["task_prompt"])
            self.assertEqual(cfg["cameras"]["front"]["serial"], "123456")
            self.assertEqual(yaml.safe_load(path.read_text()), old)
            path.write_text(yaml.safe_dump(dict(old, task_prompt="other task")))
            self.assertEqual(stages.load_config({"config": str(path)}, [])["task_prompt"], "other task")

    def test_explicit_prompt_overrides_old_local_config(self):
        with TemporaryDirectory() as tmp:
            old = dict(self.cfg, task_prompt="pick up the connector, hand it over to the other hand, and insert it into the port")
            path = Path(tmp) / "robot.local.yaml"
            path.write_text(yaml.safe_dump(old))
            argv = ["--stage.config=" + str(path)] + self.valid[:-1] + ["--dataset.single_task=custom prompt"]
            stage, args = stages.split_args(argv)
            stages.validate_options(stage, args, stages.load_config(stage, args))
            self.assertEqual(stages.arg_value(args, "--dataset.single_task"), "custom prompt")

    def test_yaml_serial_and_explicit_live_opt_in(self):
        for name, camera in self.cfg["cameras"].items():
            camera["serial"] = f"<{name.upper()}_SERIAL>"
        stage, args = stages.split_args(self.valid)
        self.assertTrue(stages.validate_options(stage, args, self.cfg))
        self.assertIn("--robot.cameras=", args[-1])
        stage, args = stages.split_args(self.valid + ["--robot.address=" + self.cfg["robot"]["address"]])
        stage.update(mock="false", confirm_real="true")
        with self.assertRaises(SystemExit):
            stages.validate_options(stage, args, self.cfg)
        for name in self.cfg["cameras"]:
            self.cfg["cameras"][name]["serial"] = "123456"
        with self.assertRaises(SystemExit):
            stages.validate_options(stage, args, self.cfg)
        for i, name in enumerate(self.cfg["cameras"]):
            self.cfg["cameras"][name]["serial"] = str(123456 + i)
        self.assertFalse(stages.validate_options(stage, args, self.cfg))
        del self.cfg["cameras"]["right"]
        with self.assertRaises(SystemExit):
            stages.cameras_arg(self.cfg, False)

    def test_live_device_inventory_is_checked_before_robot_probe(self):
        try:
            from lerobot_robot_rby1 import model_probe
        except ImportError as exc:
            self.skipTest(str(exc))
        cfg = SimpleNamespace(
            address="test",
            connect_timeout_sec=0,
            cameras={"front": SimpleNamespace(serial_number_or_name="123")},
        )
        devices = []
        rs = SimpleNamespace(
            context=lambda: SimpleNamespace(query_devices=lambda: devices),
            camera_info=SimpleNamespace(serial_number="serial"),
        )
        with (
            patch.dict(sys.modules, {"pyrealsense2": rs}),
            patch.object(model_probe, "detect_model_and_version", return_value=("m", "1.3")) as probe,
        ):
            with self.assertRaises(SystemExit):
                stages.check_live_devices(cfg)
            probe.assert_not_called()
            devices.append(SimpleNamespace(get_info=lambda key: "123"))
            with self.assertRaises(SystemExit):
                stages.check_live_devices(cfg)
            probe.return_value = ("m", "1.2")
            stages.check_live_devices(cfg)
            self.assertEqual((cfg.model, cfg.version), ("m", "1.2"))

    def test_resume_rejects_mixed_sources_and_orphans(self):
        with TemporaryDirectory() as folder:
            ds, meta = Path(folder) / "data", Path(folder) / "meta"
            (ds / "meta").mkdir(parents=True)
            (ds / "meta/info.json").write_text(
                json.dumps(
                    {
                        "total_episodes": 1,
                        "robot_type": "rby1",
                        "fps": 30,
                        "codebase_version": "v3.0",
                    }
                )
            )
            (meta / "episodes").mkdir(parents=True)
            (meta / "torque").mkdir()
            (meta / "episodes/episode_000000.json").write_text('{"episode_index":0,"mock":true}')
            with self.assertRaises(SystemExit):
                stages.validate_destination(ds, meta, True, {"mock": True})
            (meta / "torque/episode_000000.npz").touch()
            with self.assertRaises(SystemExit):
                stages.validate_destination(ds, meta, True, {"mock": False})
            stages.validate_destination(ds, meta, True, {"mock": True})

    def test_same_arguments_twice_record_into_new_stamped_folders(self):
        try:
            import lerobot.scripts.lerobot_record as lr
            import lerobot_robot_rby1  # noqa: F401
        except ImportError as exc:
            self.skipTest(str(exc))
        roots, ids = [], []

        def lerobot_record(config):
            roots.append(config.dataset.root)
            ids.append(config.dataset.repo_id)
            roots[-1].mkdir(parents=True, exist_ok=config.resume)
            hooks.call_args.args[1].start_loop(recording=True, duration=1)

        with (
            TemporaryDirectory() as tmp,
            patch.object(stages, "install_hooks") as hooks,
            patch.object(lr, "record", lerobot_record),
            patch.object(stages.importlib.metadata, "version", return_value="test"),
            patch("sys.stdin", io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            argv = ["--mock", "--dataset.repo_id=local/resfit_mock", f"--dataset.root={tmp}/resfit_mock"]
            stages.main(argv)
            time.sleep(1.1)
            stages.main(argv)
            self.assertEqual(len(set(roots)), 2)
            self.assertFalse((Path(tmp) / "resfit_mock").exists())
            self.assertEqual([i.removeprefix("local/") for i in ids], [r.name for r in roots])
            for root in roots:
                self.assertRegex(root.name, r"^resfit_mock_\d{8}_\d{6}$")
                self.assertTrue((root / "resfit_meta/episodes").is_dir())
                self.assertTrue((root / "resfit_meta/torque").is_dir())
                self.assertFalse(root.with_name(root.name + "_resfit_meta").exists())
            with patch.object(stages, "validate_destination") as check:
                stages.main(self.valid + [f"--dataset.root={roots[0]}", "--resume=true"])
            meta = roots[0] / "resfit_meta"
            self.assertEqual(check.call_args.args[:3], (roots[0], meta, True))
            self.assertEqual(roots[-1], roots[0])
            stages.main(argv[:-1] + [f"--dataset.root={tmp}/other", f"--stage.meta_dir={tmp}/custom"])
            suffix = roots[-1].name.removeprefix("other")
            self.assertTrue((Path(tmp) / ("custom" + suffix) / "episodes").is_dir())
            self.assertFalse((roots[-1] / "resfit_meta").exists())
            with self.assertRaisesRegex(SystemExit, "resfit_meta"):
                stages.main(argv + [f"--stage.meta_dir={tmp}/resfit_mock/meta"])
            with self.assertRaisesRegex(SystemExit, "별도 경로"):
                stages.main(self.valid + [f"--dataset.root={tmp}/rby1_connector_pilot_20261216_101500", "--resume=true"])

    def test_recorded_command_follows_plugin_clip(self):
        try:
            from lerobot_robot_rby1.constants import LEFT_ARM_Q_MAX

            from rby1_resfit.robot.recording_rby1 import COMMAND_KEYS, RecordingRby1
        except ImportError as exc:
            self.skipTest(str(exc))
        # No constructor, SDK session, physical device or connection.
        robot = object.__new__(RecordingRby1)
        robot._resfit_obs_count = 17
        action = dict.fromkeys(COMMAND_KEYS, 0.0)
        action["left_arm_0"] = 8.0
        action["left_gripper_0"] = 1.4
        with patch.object(robot, "_send_command", side_effect=lambda value: value):
            robot.send_action(action)
            target = robot.resfit_take_command(COMMAND_KEYS)
            self.assertAlmostEqual(target[7], LEFT_ARM_Q_MAX[0], places=5)
            self.assertEqual(target[15], 1.0)
            with self.assertRaises(RuntimeError):
                robot.resfit_take_command(COMMAND_KEYS)
            with self.assertRaises(ValueError):
                robot.send_action({**action, "left_arm_1": np.nan})


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.record = StageRecorder(self.path, "full", 30, "task", "left", {"mock": True})
        self.record.say = lambda msg: None

    def episode(self, keys, duration=60, index=0, align=True):
        r = self.record
        r.events = {}
        r.start_loop(recording=True, duration=duration)
        r.on_add_frame()
        if align:
            r.on_key("a")
        r.on_add_frame()
        for key in keys:
            r.on_key(key)
        r.end_loop()
        r.finish_save(r.begin_save(index), 2)
        return json.loads((self.path / f"episodes/episode_{index:06d}.json").read_text())

    def test_success_requires_explicit_confirm_and_valid_transition(self):
        for i, (keys, outcome) in enumerate(
            (
                ("n", "unreviewed"),
                ("0", "failure"),
                ("01", "failure"),
                ("1", "success"),
                ("1q", "aborted"),
                ("q1", "aborted"),
                ("q", "aborted"),
            )
        ):
            with self.subTest(keys=keys):
                meta = self.episode(keys, index=i)
                self.assertEqual(meta["outcome"], outcome)
                self.assertEqual(meta["success"], outcome == "success")
        self.assertFalse(self.episode("1", index=8, align=False)["success"])
        self.assertEqual(self.episode("", duration=0, index=9)["outcome"], "timeout")

    def test_align_only_gate_skips_setup_and_preserves_indices(self):
        try:
            import lerobot_robot_rby1  # noqa: F401
        except ImportError as exc:
            self.skipTest(str(exc))

        # Drive the exact installed hooks using in-memory frame and command stubs.
        class Dataset:
            num_episodes = 0

            def __init__(self):
                self.episode_buffer = {"size": 0}
                self.features = {"action": {"names": []}}
                self.actions = []

            def add_frame(self, frame):
                self.actions.append(frame["action"])
                self.episode_buffer["size"] += 1

            def save_episode(self):
                self.num_episodes += 1

            def clear_episode_buffer(self):
                self.episode_buffer = {"size": 0}

        r = StageRecorder(self.path, "align_only", 30, "task", "left", {"mock": False})
        r.say = lambda msg: None
        r.robot = SimpleNamespace(resfit_take_command=lambda names: r.robot.call)
        ds = Dataset()

        def loop(*, dataset, control_time_s):
            for i in range(20):
                r.robot.call = i
                if i == 9:
                    r.on_key("a")
                dataset.add_frame({"action": -1})
            r.on_key("1")

        lr = SimpleNamespace(
            make_robot_from_config=None,
            make_teleoperator_from_config=None,
            record=None,
            init_keyboard_listener=None,
            LeRobotDataset=Dataset,
            record_loop=loop,
        )
        with ExitStack() as stack:
            stages.install_hooks(lr, r, mock=True, stack=stack)
            lr.record_loop(dataset=ds, control_time_s=10)
            ds.save_episode()
            self.assertEqual(ds.actions, list(range(9, 20)))
            self.assertFalse(r.accept_frame())
            with self.assertRaises(SystemExit):
                Dataset().save_episode()
        self.assertIs(lr.record_loop, loop)
        meta = json.loads((self.path / "episodes/episode_000000.json").read_text())
        self.assertEqual(meta["align_start_frame"], 0)
        self.assertEqual(meta["num_frames"], 11)
        self.assertTrue(meta["success"])
        with np.load(self.path / meta["torque_file"]) as data:
            np.testing.assert_array_equal(data["frame_index"], np.arange(11))
            np.testing.assert_allclose(data["dataset_timestamp"], np.arange(11) / 30)

    def test_reset_does_not_approve_or_realign_unreviewed_episode(self):
        r = self.record
        r.start_loop(recording=True, duration=20)
        r.on_add_frame()
        r.on_key("a")
        r.on_add_frame()
        r.on_key("right")
        r.end_loop()
        r.start_loop(recording=False, duration=20)
        r.on_key("a")
        r.on_key("1")
        ep = r.begin_save(0)
        self.assertFalse(ep.success)
        self.assertEqual(ep.align_frame, 0)

    def test_save_does_not_queue_arrows_for_next_loop(self):
        r = self.record
        r.start_loop(recording=True, duration=20)
        r.on_add_frame()
        r.end_loop()
        r.begin_save(0)
        for key in ("right", "left", "n", "r", "a", "1", "0"):
            r.on_key(key)
        self.assertFalse(r.events.get("exit_early"))
        self.assertFalse(r.events.get("rerecord_episode"))
        r.start_loop(recording=True, duration=20)
        self.assertFalse(r.events["exit_early"])
        r.end_loop()
        r.on_key("q")
        self.assertTrue(r.events["stop_recording"])

    def test_manual_review_stop_key_and_timeout_lock(self):
        args = ["edit", "--meta-dir", str(self.path), "--episode", "0", "--success", "true"]
        self.episode("n")
        with patch.object(sys, "argv", args), redirect_stdout(io.StringIO()):
            edit_stage_meta.main()
        approved = json.loads((self.path / "episodes/episode_000000.json").read_text())
        self.assertEqual((approved["outcome"], approved["outcome_source"]), ("success", "manual"))
        self.assertTrue(approved["success"])
        # Ended with the stop key: labelled from the video, marked manual (QA then accepts its q).
        self.assertEqual(self.episode("q", index=1)["outcome"], "aborted")
        args[4] = "1"
        with patch.object(sys, "argv", args), redirect_stdout(io.StringIO()):
            edit_stage_meta.main()
        reviewed = json.loads((self.path / "episodes/episode_000001.json").read_text())
        self.assertEqual((reviewed["outcome"], reviewed["success"], reviewed["outcome_source"]), ("success", True, "manual"))
        self.assertIn("q", [k["key"] for k in reviewed["keys"]])
        self.assertEqual(self.episode("", duration=0, index=2)["outcome"], "timeout")
        args[4] = "2"
        with patch.object(sys, "argv", args), self.assertRaises(SystemExit):
            edit_stage_meta.main()


class PilotTests(unittest.TestCase):
    def setUp(self):
        n = 4
        self.meta = {
            "episode_index": 0,
            "mock": False,
            "success": True,
            "outcome": "success",
            "robot_model": "m",
            "robot_version": "1.2",
            "demo_type": "full",
            "keys": [],
            "fps": 30,
            "num_frames": n,
            "align_start_frame": 1,
            "insert_hand": "left",
        }
        self.z = {key: np.zeros((n, 26)) for key in STATE_FIELDS}
        self.z.update(
            frame_index=np.arange(n),
            obs_count=np.arange(1, n + 1),
            dataset_timestamp=np.arange(n) / 30,
            state_time=np.arange(n) / 32,
            obs_wall_time=np.arange(n) / 30,
            add_frame_wall_time=np.arange(n) / 30,
            right_arm_idx=np.arange(10, 17),
            left_arm_idx=np.arange(17, 24),
        )
        self.z["position"][:, 17] = np.arange(n) / 32
        self.z["torque"][:, 17:24] = 8

    def test_candidates_only_use_validated_successes_and_measured_intervals(self):
        fk = lambda q: q[17:20]
        items = [(self.meta, self.z)]
        self.assertAlmostEqual(ee_speed(items, fk)["p99"], 1.0)
        self.assertEqual(force(items, np.full(26, 12.0))["left"]["candidate_tau_th"], [6.0] * 7)
        self.assertEqual(force(items, None), {})
        for reject in (
            {"mock": True},
            {"success": False},
            {"outcome": "aborted"},
            {"robot_version": "1.3"},
            {"keys": [{"key": "q"}]},
        ):
            items = [({**self.meta, **reject}, self.z)]
            self.assertEqual(ee_speed(items, fk), {})
            self.assertEqual(force(items, np.full(26, 12.0)), {})

    def test_missing_repeated_inverted_or_slow_samples(self):
        for values in (
            {"position": np.full((4, 26), np.nan)},
            {"obs_count": np.array([1, 2, 2, 4])},
            {"state_time": np.array([0, 2, 1, 3])},
            {"frame_index": np.arange(5)},
            {"left_arm_idx": np.arange(10, 17)},
            {"dataset_timestamp": np.arange(4) / 10},
        ):
            with self.assertRaises(ValueError):
                validate_samples(self.meta, {**self.z, **values})
        slow = {**self.z, "add_frame_wall_time": np.arange(4) / 20}
        self.assertEqual(force([(self.meta, slow)], np.full(26, 12.0)), {})
