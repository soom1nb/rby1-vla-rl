"""Robot-free tests for the port pose capture, pilot_report candidates, start catalogue and attempt video."""

import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock as Stub
from types import SimpleNamespace
from unittest.mock import patch

import av
import numpy as np

from rby1_resfit.executor.kinematics import ModelM, Port
from rby1_resfit.executor.run import Mock, mock_setup
from rby1_resfit.executor.stage_detector import Rule
from rby1_resfit.safety.checks import Rejected
from rby1_resfit.tools import capture_port_pairs as cap
from rby1_resfit.tools import pilot_report as pr
from rby1_resfit.tools import sample_starts
from rby1_resfit.tools.episode_logger import EpisodeVideo

TOOL = Path(cap.__file__)


def seated_pairs(model, n=5, depth=0.02, jitter=3e-4, seed=0):
    """Mouth poses near one q and seated poses `depth` along the EE z axis."""
    rng = np.random.default_rng(seed)
    home = Mock(model).observe()
    pose = model.fk(home.q)
    port = Port(pose[:3, 3], pose[:3, :3], pose[:3, :3], depth)
    approach, inserted = [], []
    for _ in range(n):
        q = home.q.copy()
        q[model.left] += rng.uniform(-jitter, jitter, 7)
        state = np.r_[q[model.right], q[model.left], 1.0, 0.0]
        seated = q.copy()
        for _ in range(20):  # small DLS steps along port +z
            _, inverse, R = model.features(seated, np.r_[seated[model.right], seated[model.left], state[14:]], port,
                                           (0, 1, 2))
            seated[model.left] += inverse[:, :3] @ (R @ np.array([0.0, 0.0, depth / 20]))
        approach.append(q)
        inserted.append(seated)
    return np.stack(approach), np.stack(inserted)


class CaptureToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = ModelM()
        cls.approach, cls.inserted = seated_pairs(cls.model)

    def capture(self):
        current = {"q": None}

        def read_q():
            return current["q"]

        pc = cap.PairCapture(read_q, samples=3, sleep=lambda _: None)
        return pc, current

    def test_only_read_calls_on_the_robot(self):
        source = TOOL.read_text()
        for call in ("send_command", "power_on", "servo_on", "enable_control_manager", "create_command_stream",
                     "move_to", "set_", "reset_fault", "cancel_control", "send_action"):
            self.assertNotIn(call, source, call)
        robot = Stub(spec=["connect", "model", "get_state", "disconnect"])
        robot.connect.return_value = True
        robot.model.return_value.robot_joint_names = list(self.model.model.robot_joint_names)
        with patch("lerobot_robot_rby1.model_probe.detect_model_and_version", return_value=("m", "1.2")), \
                patch("rby1_sdk.create_robot_m", return_value=robot) as create:
            self.assertIs(cap.connect_read_only("192.168.30.1:50051"), robot)
        create.assert_called_once()
        with patch("lerobot_robot_rby1.model_probe.detect_model_and_version", return_value=("a", "1.2")):
            with self.assertRaisesRegex(SystemExit, "Model M"):
                cap.connect_read_only("192.168.30.1:50051")

    def test_keys_pairs_undo_and_quit(self):
        pc, current = self.capture()
        self.assertIn("a", pc.key("i"))  # seated before mouth
        for k in range(5):
            current["q"] = self.approach[k]
            pc.key("a")
            current["q"] = self.inserted[k]
            pc.key("i")
        self.assertEqual(len(pc.pairs), 5)
        current["q"] = self.approach[0]
        pc.key("a")
        self.assertIn("취소", pc.key("u"))
        self.assertEqual(len(pc.pairs), 5)
        pc.key("u")
        self.assertEqual(len(pc.pairs), 4)
        self.assertIn("5", pc.key("w"))
        current["q"] = self.approach[4]
        pc.key("a")
        current["q"] = self.inserted[4]
        pc.key("i")
        self.assertEqual(pc.key("w"), "done")
        self.assertNotEqual(pc.key("q"), "abort")
        pc.key("h")
        self.assertNotEqual(pc.key("q"), "abort")
        self.assertEqual(pc.key("q"), "abort")

    def test_repeated_sdk_time_is_read_again(self):
        times = iter([1.0, 1.0, 1.0, 2.0, 2.0, 2.0, 2.0])
        robot = Stub()
        robot.get_state.side_effect = lambda: Stub(timestamp=next(times), position=np.zeros(26))
        read = cap.fresh_reader(robot, retries=3, sleep=lambda _: None)
        read()
        read()  # two repeats of 1.0, then 2.0
        with self.assertRaisesRegex(ValueError, "갱신"):
            read()  # 2.0 three more times
        self.assertEqual(robot.get_state.call_count, 7)

    def test_moving_arm_is_refused(self):
        values = iter(np.linspace(0, 0.01, 3))
        pc = cap.PairCapture(lambda: np.full(26, next(values)), samples=3, sleep=lambda _: None)
        with self.assertRaises(cap.Stationary):
            pc.key("a")
        self.assertIsNone(pc.pending)

    def test_save_and_check(self):
        pc, current = self.capture()
        for a, b in zip(self.approach, self.inserted, strict=True):
            current["q"] = a
            pc.key("a")
            current["q"] = b
            pc.key("i")
        with TemporaryDirectory() as d:
            path = Path(d) / "pairs.npz"
            report = pc.save(path, {"operator": "test"})
            self.assertTrue(report["ok"], report)
            self.assertAlmostEqual(report["depth_m"], 0.02, delta=5e-4)
            self.assertLess(max(report["direction_error_deg"]), 2.0)
            with np.load(path) as data:
                self.assertEqual(data["approach_q"].shape, (5, 26))
                self.assertEqual(json.loads(str(data["meta"]))["check"]["ok"], True)
            with self.assertRaises(FileExistsError):
                pc.save(path, {})
        bad = cap.check_pairs(self.approach, self.approach + 0.0)
        self.assertFalse(bad["ok"])
        self.assertIsNone(bad["direction_error_deg"])


def recorded(index, *, align, left, right, left_cmd, right_cmd, q=None, action=None):
    t = len(left)
    state = np.zeros((t, 16))
    state[:, 14], state[:, 15] = right, left
    act = np.zeros((t, 16)) if action is None else action
    act[:, 14], act[:, 15] = right_cmd, left_cmd
    return pr.Recorded(index, align, state, act, np.zeros((t, 26)) if q is None else q)


class PilotReportTests(unittest.TestCase):
    def test_settled_and_midpoint(self):
        command = np.r_[np.ones(20), np.zeros(20)]
        settled = pr._settled(command, closed=True)
        self.assertFalse(settled[:35].any())  # the 16th closed frame is the first settled one
        self.assertTrue(settled[35:].all())
        self.assertEqual(pr._midpoint({"p99.9": 0.2}, {"p0.1": 0.6}), 0.4)
        self.assertIsNone(pr._midpoint({"p99.9": 0.6}, {"p0.1": 0.5}))
        self.assertIsNone(pr._midpoint({}, {"p0.1": 0.5}))

    def test_grip_candidates(self):
        t, a = 60, 30
        left = np.r_[np.full(20, 0.5), np.full(t - 20, 0.2)]  # opened, then holding the connector
        left_cmd = np.r_[np.ones(20), np.zeros(t - 20)]
        right = np.r_[np.full(a, 0.1), np.full(t - a, 0.95)]  # holding, then released at alignment
        right_cmd = np.r_[np.zeros(a), np.ones(t - a)]
        ep = recorded(0, align=a, left=left, right=right, left_cmd=left_cmd, right_cmd=right_cmd)
        empty = recorded(1, align=None, left=np.full(t, 0.02), right=np.ones(t), left_cmd=np.zeros(t),
                         right_cmd=np.ones(t))
        g = pr.grip([ep], [empty])
        self.assertEqual((g["close"], g["opened"], g["empty"]), (0.35, 0.525, 0.11))
        self.assertEqual(g["notes"], [])
        g = pr.grip([ep], [])
        self.assertIsNone(g["empty"])
        self.assertTrue(any("empty" in n for n in g["notes"]))

    def test_motion_candidates(self):
        t, a = 40, 10
        action = np.zeros((t, 16))
        action[:, :14] = np.arange(t)[:, None] * 0.001
        q_state = np.zeros((t, 16))
        q_state[1:, :14] = action[:-1, :14] + 0.002
        ep = pr.Recorded(0, a, q_state, action, np.zeros((t, 26)))
        m = pr.motion([ep])
        np.testing.assert_allclose(m["candidate_step_rad"], [0.0015] * 14, atol=1e-6)
        np.testing.assert_allclose(m["candidate_tracking_rad"], [0.004] * 14, atol=1e-6)

    def test_port_geometry_candidates(self):
        class FakeModel:
            def fk(self, q, right=False):
                if right:
                    m = np.eye(4)
                    m[:3, 3] = q[6:9]
                    return m
                return q

            def target(self, q, a):
                return np.r_[a[:6], q[6:]]

        class FakePort:
            depth = 0.02

            def error(self, pose):
                return np.asarray(pose[:6], dtype=float)

        def episode(index, start, rot):
            t = 31
            z = np.linspace(start[2], 0.0195, t)
            q = np.zeros((t, 26))
            q[:, 0], q[:, 1], q[:, 2] = start[0], start[1], z
            q[:, 3:6] = rot
            q[:, 6:9] = [0.3, -0.2, 0.9]
            action = np.zeros((t, 16))
            action[:, :6] = q[:, :6]
            action[-1, 2] = 0.021  # commanded 1 mm past the seat
            return pr.Recorded(index, 0, np.zeros((t, 16)), action, q)

        eps = [episode(3, (0.003, 0.0, -0.02), (0.01, -0.02, 0.05)), episode(4, (0.0, 0.004, -0.03), (0, 0, 0))]
        g = pr.port_geometry(eps, FakePort(), FakeModel())
        distance = [np.linalg.norm([0.003, 0, -0.02]), np.linalg.norm([0, 0.004, -0.03])]
        near = float(np.percentile(distance, 95))
        self.assertAlmostEqual(g["candidate_near_m"], round(near, 4))
        self.assertAlmostEqual(g["candidate_far_m"], round(1.6 * near, 4))
        self.assertAlmostEqual(g["candidate_over_insertion_m"], 0.0012)
        tilt = g["align_start_angle"]["by_episode"][3]
        np.testing.assert_allclose(tilt, np.degrees([0.01, -0.02, 0.05]), atol=1e-3)
        self.assertAlmostEqual(g["align_start_angle"]["tilt_deg"]["max"], np.degrees(np.hypot(0.01, 0.02)), places=4)
        self.assertEqual(g["candidate_right_min_m"], [0.28, -0.22, 0.88])
        self.assertIn("proxy_scale_m", g)

    def test_candidates_use_safety_yaml_keys(self):
        import yaml

        forces = {"right": {"candidate_tau_th": [1.0] * 7, "candidate_i_th": [2.0] * 7},
                  "left": {"candidate_tau_th": [3.0] * 7, "candidate_i_th": [4.0] * 7}}
        motions = {"candidate_tracking_rad": list(range(14)), "candidate_step_rad": list(range(14))}
        out = pr.safety_candidates(forces, {"candidate_v_port": 0.05}, {"close": 0.3}, motions,
                                   {"proxy_scale_m": [0.002] * 3}, None)
        raw = yaml.safe_load((Path(pr.__file__).resolve().parents[1] / "configs/safety.yaml").read_text())
        for section in ("limits", "gate"):
            self.assertLessEqual(set(out[section]), set(raw[section]), section)
        self.assertEqual(out["limits"]["tracking_rad"]["left"], list(range(7, 14)))
        self.assertEqual(out["residual"]["action_scale_source"], "proxy (no π0.5)")
        out = pr.safety_candidates({}, {}, {}, {}, {}, {"suggested_scale_m": [0.001] * 3})
        self.assertEqual(out["residual"]["action_scale_m"], [0.001] * 3)
        self.assertTrue(re.search(r"safety_candidates", Path(pr.__file__).read_text()))


class StartCatalogueTests(unittest.TestCase):
    def test_starts_exclude_training_and_require_manual_match(self):
        model = ModelM()
        port, _, _ = mock_setup(model)
        obs = Mock(model).observe()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            states = np.tile(obs.state, (12, 1))
            states[3:6, 14:] = (0, 1)
            meta = {"episode_index": 0, "task": sample_starts.task(), "demo_type": "full",
                    "align_start_frame": 10, "torque_file": "telemetry.npz"}
            review = SimpleNamespace(approved=[meta], excluded={}, records=[{}])
            np.savez(root / meta["torque_file"], position=np.tile(obs.q, (12, 1)))
            frames = {"observation.state": SimpleNamespace(to_pylist=states.tolist)}
            with (
                patch.object(sample_starts, "review_episodes", return_value=review),
                patch.object(sample_starts, "read_frames", return_value=frames),
            ):
                data = sample_starts.build(root, port, Rule(), "train", meta_dir=root)
                with self.assertRaisesRegex(ValueError, "training pose"):
                    sample_starts.build(root, port, Rule(), "evaluation", exclude=data, meta_dir=root)
                with self.assertRaisesRegex(ValueError, "rules differ"):
                    sample_starts.build(root, port, Rule(near=0.04), "evaluation", exclude=data, meta_dir=root)
                states[3:6, 14:] = (1, 0)
                with self.assertRaisesRegex(ValueError, "handover"):
                    sample_starts.build(root, port, Rule(), "train", meta_dir=root)
            path = root / "train.json"
            path.write_text(json.dumps(data))
            ref = sample_starts.load(path, "train", model, port)["starts"][0]
            self.assertEqual(ref["frame"], 10)
            with self.assertRaisesRegex(ValueError, "split"):
                sample_starts.load(path, "evaluation", model, port)
            check = sample_starts.StartCheck(ref, [0.001] * 4, model)
            check(obs)
            obs.state[-1] = 1
            with self.assertRaises(Rejected):
                check(obs)

    def test_ab_plan_from_an_evaluation_catalogue(self):
        from rby1_resfit.tools import ab_assign

        model = ModelM()
        port, _, _ = mock_setup(model)
        obs = Mock(model).observe()
        ref = sample_starts.entry(model, port, obs.q, obs.state, 3, 10)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            port.save(root / "port.npz")
            data = {"split": "evaluation", "rule": {}, "task": sample_starts.task(), "calibration_id": port.id,
                    "starts": [ref], "excluded_seeds": [ref["seed"] + 1]}
            (root / "eval.json").write_text(json.dumps(data))
            argv = ["ab_assign", "plan", str(root / "plan"), "--pairs", "1", "--seed", "3",
                    "--catalogue", str(root / "eval.json"), "--calibration", str(root / "port.npz")]
            with patch("sys.argv", argv), patch("builtins.print"):
                ab_assign.main()
            trials = json.loads((root / "plan/ab_key.json").read_text())["trials"]
            self.assertEqual({(t["start_id"], t["reset_seed"]) for t in trials}, {(ref["id"], ref["seed"])})
            with patch("sys.argv", argv[:-2]), self.assertRaises(SystemExit), patch("sys.stderr"):
                ab_assign.main()


class AttemptVideoTests(unittest.TestCase):
    def test_frames_match_commands_and_files_are_not_overwritten(self):
        env = Mock(ModelM())
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "attempt"
            folder.mkdir()
            video = EpisodeVideo(folder)
            with video:
                for steps in range(4):
                    video(env.observe(), steps)
            frames = json.loads((folder / "frames.json").read_text())
            self.assertEqual([f["after_commands"] for f in frames], [0, 1, 2, 3])
            evidence = video.evidence(root)
            self.assertEqual(evidence, {"front_video": "attempt/front.mp4", "left_video": "attempt/left.mp4"})
            for path in evidence.values():
                with av.open(str(root / path)) as container:
                    self.assertEqual(sum(1 for _ in container.decode(video=0)), len(frames))
            with self.assertRaises(FileExistsError), EpisodeVideo(folder):
                pass


if __name__ == "__main__":
    unittest.main()
