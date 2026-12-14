"""Robot-free tests for the real-robot executor: safety file, hold commands, adapter, stages."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock as Stub
from unittest.mock import patch

import numpy as np
import torch
import yaml

from rby1_resfit.executor import robot_run
from rby1_resfit.executor.exchange import Exchange
from rby1_resfit.executor.kinematics import ModelM, Port
from rby1_resfit.executor.operator import Operator
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.executor.run import Mock, mock_setup
from rby1_resfit.rl import retention
from rby1_resfit.rl.learner import Learner, LearnerConfig, compose_action
from rby1_resfit.rl.learner_service import Service, require_cuda
from rby1_resfit.rl.replay import Episode, Replay
from rby1_resfit.robot import hold_rby1
from rby1_resfit.robot.hold_rby1 import HoldRby1, check_config
from rby1_resfit.safety.checks import Rejected
from rby1_resfit.safety.config import DEFAULT, Hold, Incomplete, load_safety
from rby1_resfit.tests.test_rl import make_episode

QUIET = {"say": lambda _: None}


def write_safety(folder: Path, **changes) -> Path:
    raw = robot_run.mock_safety()
    for dotted, value in changes.items():
        node = raw
        *parents, leaf = dotted.split(".")
        for name in parents:
            node = node[name]
        node[leaf] = value
    path = folder / f"safety_{len(list(folder.glob('safety_*.yaml')))}.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


def ready_port(robot, model) -> Port:
    robot.get_observation()
    pose = model.fk(np.asarray(robot.resfit_latest()[0].arrays["position"]))
    return Port(pose[:3, 3], pose[:3, :3], pose[:3, :3], 0.02)


class SafetyFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name)

    def test_repository_file_is_undecided_and_refused(self):
        with self.assertRaises(Incomplete) as caught:
            load_safety(DEFAULT)
        self.assertIn("limits.torque_nm.right", caught.exception.missing)
        self.assertIn("hold.hold_time_s", caught.exception.missing)
        self.assertIn("gate.empty", caught.exception.missing)

    def test_filled_file_loads_and_digest_ignores_approval(self):
        s = load_safety(write_safety(self.folder))
        self.assertTrue(s.approved)
        self.assertIsNone(s.rule.empty)  # "off"
        self.assertEqual(s.limits.torque.shape, (14,))
        self.assertEqual(s.max_steps, 60)
        other = load_safety(write_safety(self.folder, approved_by="someone else", approved_date="2026-12-20"))
        self.assertEqual(s.digest, other.digest)
        changed = load_safety(write_safety(self.folder, **{"limits.over_insertion_m": 0.003}))
        self.assertNotEqual(s.digest, changed.digest)

    def test_unapproved_and_inconsistent_values(self):
        s = load_safety(write_safety(self.folder, approved_by=None))
        with self.assertRaises(Incomplete):
            s.require_approval()
        with self.assertRaisesRegex(ValueError, "max_pause"):
            load_safety(write_safety(self.folder, **{"limits.max_pause_s": 0.8}))
        with self.assertRaisesRegex(ValueError, "retreat_speed"):
            load_safety(write_safety(self.folder, **{"reset.retreat_speed_mps": 0.5}))
        with self.assertRaises(ValueError):
            load_safety(write_safety(self.folder, **{"limits.torque_nm": {"right": [1.0] * 6, "left": [1.0] * 7}}))

    def test_learner_limits_must_match(self):
        s = load_safety(write_safety(self.folder))
        s.check_learner(LearnerConfig())
        with self.assertRaises(ValueError):
            s.check_learner(LearnerConfig(action_scale=(0.003, 0.002, 0.003)))
        with self.assertRaises(ValueError):
            s.check_learner(LearnerConfig(rotation_axes=(0,), rotation_scale=(0.01,)))


class OperatorTests(unittest.TestCase):
    def test_keys(self):
        op = Operator(**QUIET)
        for ch in "05":
            op.on_key(ch)
        self.assertEqual(op.outcome(), "F5")
        op.on_key("1")
        self.assertEqual(op.outcome(), "success")
        op.on_key("s")
        self.assertEqual(op.outcome(), "F8")  # s overrides a success key
        op.on_key("0")
        op.on_key("9")
        self.assertEqual(op.take_verdict(), "success")
        op.on_key("r")
        op.on_key("t")
        self.assertTrue(op.take("start") and op.take("reset"))
        self.assertFalse(op.take("start"))
        op.begin()
        self.assertFalse(op.stopped)
        op.on_key("q")
        self.assertTrue(op.quit)
        self.assertEqual(op.outcome(), "x")

    def test_closed_terminal_is_quit(self):
        alive = [True]
        op = Operator(alive=lambda: alive[0], **QUIET)
        self.assertFalse(op.quit)
        alive[0] = False
        self.assertTrue(op.quit)
        self.assertEqual(op.outcome(), "x")


class HoldCommandTests(unittest.TestCase):
    def test_config_must_be_joint_position_both_arms(self):
        from lerobot_robot_rby1.config_rby1 import Rby1Config

        with self.assertRaisesRegex(ValueError, "move_to_ready_on_connect"):
            check_config(Rby1Config())
        with self.assertRaisesRegex(ValueError, "use_impedance"):
            check_config(Rby1Config(move_to_ready_on_connect=False, use_impedance=True))
        check_config(Rby1Config(move_to_ready_on_connect=False))

    def test_hold_time_reaches_every_arm_command(self):
        robot = robot_run.mock_robot(Hold(1.0, 0.5, 5.0))
        robot._max_qdot, robot._max_qddot = np.ones(26), np.ones(26)
        robot._stream = Stub()
        rby = Stub()
        action = {f"{side}_arm_{i}": 0.0 for side in ("right", "left") for i in range(7)}
        with patch.object(hold_rby1.cb, "build_limb_command") as spy:
            HoldRby1._send_joint_action(robot, rby, action)
            self.assertEqual([c.kwargs["hold_time"] for c in spy.call_args_list], [1.0, 1.0])
            self.assertTrue(all(c.kwargs["use_impedance"] is False for c in spy.call_args_list))
            spy.reset_mock()
            with patch.dict(sys.modules, {"rby1_sdk": rby}):
                HoldRby1.hold_target(robot, np.zeros(14))
            self.assertEqual([c.kwargs["hold_time"] for c in spy.call_args_list], [5.0, 5.0])
            self.assertEqual([c.kwargs["minimum_time"] for c in spy.call_args_list], [0.5, 0.5])
        self.assertEqual(robot._stream.send_command.call_count, 2)
        with self.assertRaises(ValueError):
            HoldRby1.hold_target(robot, np.zeros(13))


class EnvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = ModelM()
        cls.dir = TemporaryDirectory()
        cls.safety = load_safety(write_safety(Path(cls.dir.name)))

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def make(self, commands=True):
        self.robot = robot_run.mock_robot(self.safety.hold)
        self.operator = Operator(**QUIET)
        self.now, self.ticks, self.hook = [0.0], [0], None

        def sleep(dt):
            self.now[0] += max(dt, 1e-3)
            self.ticks[0] += 1
            if self.hook:
                self.hook(self.ticks[0])

        return Rby1Env(self.robot, self.operator, mock=True, allow_real=False, commands=commands,
                       clock=lambda: self.now[0], sleep=sleep, **QUIET)

    def test_read_only_session(self):
        env = self.make(commands=False)
        obs = env.observe()
        self.assertEqual(obs.state.shape, (16,))
        np.testing.assert_allclose(obs.state[:14], obs.q[self.model.arms], atol=1e-6)
        self.now[0] += 0.01
        self.assertGreater(env.observe().timestamp, obs.timestamp)
        with self.assertRaises(Rejected):
            env.step(obs.state)
        env.stop()
        env.hold_now()
        self.assertEqual(self.robot.holds, [])
        self.assertFalse(env.allow_real)

    def test_step_stop_and_fixed_heartbeat(self):
        env = self.make()
        obs = env.observe()
        command = obs.state.copy()
        command[7] += 0.01
        final, after, outcome = env.step(command)
        np.testing.assert_allclose(final, command, atol=1e-6)
        self.assertAlmostEqual(after.state[7], command[7], places=5)
        self.assertEqual(outcome, "")
        env.stop()
        target = self.robot.holds[-1].copy()
        self.robot.set_pose(left=target[7:] - 0.05)  # sag: the heartbeat must not follow it
        self.now[0] += 1.0
        env.keep_holding()
        self.assertEqual(len(self.robot.holds), 1)
        self.now[0] += 2.0
        env.keep_holding()
        self.assertEqual(len(self.robot.holds), 2)
        np.testing.assert_allclose(self.robot.holds[-1], target)

    def test_retreat_moves_back_along_port_z(self):
        env = self.make()
        port = ready_port(self.robot, self.model)
        self.assertEqual(env.retreat(self.model, port, self.safety.limits, 0.01, 0.05), "")
        self.assertEqual(env.sent, 6)
        x = port.error(self.model.fk(env.observe().q))
        self.assertAlmostEqual(x[2], -0.01, delta=5e-4)
        self.assertLess(np.abs(x[:2]).max(), 5e-4)
        self.assertLess(np.abs(x[3:]).max(), 1e-3)
        self.assertTrue(self.robot.holds)
        # Already behind the mouth: nothing to do.
        sent = env.sent
        self.assertEqual(env.retreat(self.model, port, self.safety.limits, 0.01, 0.05), "")
        self.assertEqual(env.sent, sent)

    def test_retreat_skips_far_hand_and_stops_on_s(self):
        env = self.make()
        port = ready_port(self.robot, self.model)
        far = Port(port.origin + port.axes[:, 0] * 0.5, port.axes, port.approach, port.depth)
        self.assertEqual(env.retreat(self.model, far, self.safety.limits, 0.01, 0.05), "")
        self.assertEqual(env.sent, 0)
        self.hook = lambda n: n == 2 and self.operator.on_key("s")
        self.assertEqual(env.retreat(self.model, port, self.safety.limits, 0.01, 0.05), "operator stop")
        self.assertEqual(env.sent, 2)
        self.assertTrue(self.robot.holds)

    def test_teleop_takes_gripper_only_when_leader_matches(self):
        env = self.make()
        leader = robot_run.mock_leader(grippers=(1.0, 1.0))  # left leader open, robot holds closed

        def hook(n):
            if n == 5:
                self.assertEqual(self.robot._mock_cmd["left_gripper_0"], 0.0)
                leader.action["left_gripper_0"] = 0.1
            if n == 10:
                self.operator.on_key("r")

        self.hook = hook
        self.assertEqual(env.teleop_until_start(leader, self.safety.limits), "start")
        self.assertEqual(leader.resets, 1)
        self.assertEqual(self.robot.ramp_restarts, 1)
        self.assertAlmostEqual(self.robot._mock_cmd["left_gripper_0"], 0.1)
        self.assertEqual(self.robot._mock_cmd["right_gripper_0"], 1.0)
        self.assertTrue(self.robot.holds)  # r holds where teleop left it

    def test_teleop_stops_on_overload(self):
        env = self.make()
        tight = load_safety(write_safety(Path(self.dir.name), **{"limits.current_a": {"right": [0.01] * 7,
                                                                                         "left": [0.01] * 7}}))
        self.assertEqual(env.teleop_until_start(robot_run.mock_leader(), tight.limits), "stop")


class ConfirmTests(unittest.TestCase):
    def ctx(self, phase_keys="", wait_keys=""):
        op = Operator(**QUIET)
        waits = [wait_keys]

        def wait(_=0.05):
            for ch in waits[0]:
                op.on_key(ch)
            waits[0] = ""

        def phase(name, message=""):
            for ch in phase_keys:
                op.on_key(ch)

        return SimpleNamespace(operator=op, say=lambda _: None, phase=phase, wait=wait)

    def test_f8_is_final(self):
        for keys in ("x", "1", "05", ""):
            ctx = self.ctx()
            for ch in keys:
                ctx.operator.on_key(ch)
            ep = robot_run.confirm(ctx, make_episode(failure="F8"))
            self.assertEqual(ep.failure_code, "F8")

    def test_matching_invalid_and_relabel(self):
        ctx = self.ctx()
        ctx.operator.on_key("1")
        self.assertEqual(robot_run.confirm(ctx, make_episode()).failure_code, "")
        ctx.operator.on_key("x")
        self.assertIsNone(robot_run.confirm(ctx, make_episode(failure="F5")))
        timeout = robot_run.confirm(self.ctx(phase_keys="1"), make_episode(failure="F7"))
        self.assertEqual((timeout.reward[-1], timeout.failure_code, timeout.terminated, timeout.truncated),
                         (1.0, "", True, False))
        # Automatic F2 cannot become success; the operator then gives F4.
        dropped = robot_run.confirm(self.ctx(phase_keys="1", wait_keys="04"), make_episode(failure="F2"))
        self.assertEqual((dropped.failure_code, dropped.reward[-1]), ("F4", 0.0))


class ExchangeTests(unittest.TestCase):
    def test_local_folder(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            (d / "learner/actor").mkdir(parents=True)
            torch.save({"x": 1}, d / "learner/actor/ep000002.pt")
            (d / "learner/actor/latest.json").write_text(json.dumps({"file": "ep000002.pt", "episodes": 2}))
            ex = Exchange(str(d / "learner"), d / "cache")
            self.assertFalse(ex.ssh)
            meta, local = ex.latest()
            self.assertEqual((meta["episodes"], local.read_bytes()),
                             (2, (d / "learner/actor/ep000002.pt").read_bytes()))
            online = d / "online"
            online.mkdir()
            for name in ("000001.npz", "000002.npz"):
                (online / name).write_bytes(name.encode())
            (d / "learner/online").mkdir()
            (d / "learner/online/000001.npz").write_bytes(b"kept")
            ex.sync(online, "online")
            self.assertEqual((d / "learner/online/000001.npz").read_bytes(), b"kept")
            self.assertEqual((d / "learner/online/000002.npz").read_bytes(), b"000002.npz")
            ex.push(online / "000001.npz", "other")
            self.assertTrue((d / "learner/other/000001.npz").is_file())

    def test_rsync_commands(self):
        with TemporaryDirectory() as d:
            run = Stub()
            ex = Exchange("user@side:/runs/r1", Path(d), run=run)
            self.assertTrue(ex.ssh)
            ex.push(Path("/a/000003.npz"), "online")
            ex.sync(Path("/a"), "online")
            push, sync = (c.args[0] for c in run.call_args_list)
            self.assertEqual(push[-2:], ["/a/000003.npz", "user@side:/runs/r1/online/"])
            self.assertIn("--ignore-existing", sync)
            self.assertEqual(sync[-2:], ["/a/", "user@side:/runs/r1/online/"])


class RetentionTests(unittest.TestCase):
    def test_keep_and_prune(self):
        self.assertEqual(retention.keep(range(60), best=13), {0, 13, 25, 50, 57, 58, 59})
        self.assertEqual(retention.keep([3, 4], latest=3, every=25), {3, 4})
        with TemporaryDirectory() as d:
            d = Path(d)
            for n in range(30):
                (d / f"ep{n:06d}.pt").write_bytes(b"")
            (d / "latest.json").write_text("{}")
            (d / "scores.json").write_text(json.dumps({
                "ep000005.pt": {"success": 2, "valid": 4},
                "ep000010.pt": {"success": 1, "valid": 2},
                "init.pt": {"success": 9, "valid": 9},
            }))
            best = retention.best_evaluated(d / "scores.json")
            self.assertEqual(best, 10)  # tie goes to the later snapshot; unnumbered names ignored
            retention.prune(d, best=best, protect=(7,))
            left = sorted(p.name for p in d.iterdir())
            self.assertEqual(left, ["ep000000.pt", "ep000007.pt", "ep000010.pt", "ep000025.pt", "ep000027.pt",
                                    "ep000028.pt", "ep000029.pt", "latest.json", "scores.json"])


class CudaTests(unittest.TestCase):
    def test_learner_refuses_without_cuda(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            require_cuda("cpu")
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("CUDA", err.getvalue())
        with patch.object(torch.cuda, "is_available", return_value=False), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit):
                require_cuda("cuda")


class RotationResidualTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.model = ModelM()
        self.port, _, _ = mock_setup(self.model)
        self.obs = Mock(self.model).observe()

    def moved(self, axes, dx):
        error, inverse, R = self.model.features(self.obs.q, self.obs.state, self.port, axes)
        command = compose_action(self.obs.state, inverse, R, np.asarray(dx, np.float32), 0.05)
        after = self.port.error(self.model.fk(self.model.target(self.obs.q, command)))
        np.testing.assert_array_equal(command[:7], self.obs.state[:7])
        np.testing.assert_array_equal(command[14:], self.obs.state[14:])
        return inverse, after - error

    def test_off_by_default(self):
        inverse, delta = self.moved((), [0.001, 0.0, 0.0])
        self.assertEqual(inverse.shape, (7, 3))
        self.assertAlmostEqual(delta[0], 0.001, delta=5e-5)

    def test_rotation_columns_turn_about_port_axes(self):
        inverse, delta = self.moved((0, 1), [0, 0, 0, 0.01, 0])
        self.assertEqual(inverse.shape, (7, 5))
        self.assertAlmostEqual(delta[3], 0.01, delta=5e-4)
        self.assertLess(abs(delta[4]), 5e-4)
        self.assertLess(np.abs(delta[:3]).max(), 2e-4)
        _, delta = self.moved((0, 1), [0.001, 0, 0, 0, 0])
        self.assertAlmostEqual(delta[0], 0.001, delta=5e-5)
        self.assertLess(np.abs(delta[3:5]).max(), 1e-3)

    def test_config_and_widths(self):
        for axes, scale in (((0, 1, 2), (0.01,) * 3), ((0, 0), (0.01, 0.01)), ((0,), ()), ((3,), (0.01,)),
                            ((0,), (-0.01,))):
            with self.assertRaises(ValueError):
                LearnerConfig(rotation_axes=axes, rotation_scale=scale)
        cfg = LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=2, rotation_axes=(0, 1),
                            rotation_scale=(0.01, 0.02))
        self.assertEqual((cfg.width, cfg.scale[3:], cfg.output_names), (5, (0.01, 0.02), list("xyz") + ["rx", "ry"]))
        ep = make_episode()
        wide = Episode(**{**{f: getattr(ep, f) for f in Episode.__dataclass_fields__},
                          "jpinv": np.eye(7, 5)[None].repeat(len(ep) + 1, 0) * 0.5,
                          "dx_res": np.zeros((len(ep), 5)), "source": "online"})
        self.assertEqual(wide.width, 5)
        agent = Learner(cfg)
        a, dx = agent.act(*(getattr(wide, k)[0] for k in ("state", "base", "images", "pose_error", "jpinv",
                                                          "rotation")), mode="explore", rng=np.random.default_rng(1))
        self.assertEqual(dx.shape, (5,))
        self.assertTrue(np.all(np.abs(dx) <= np.array(cfg.scale) + 1e-8))
        memory = Replay(20)
        memory.add(wide)
        self.assertIn("critic_loss", agent.update(memory.sample(4, np.random.default_rng(2))))
        with self.assertRaises(ValueError):
            memory.add(replace_width(ep))
        with self.assertRaises(ValueError):
            Learner(LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=2)).act(
                wide.state[0], wide.base[0], wide.images[0], wide.pose_error[0], wide.jpinv[0], wide.rotation[0])


def replace_width(ep):
    return Episode(**{**{f: getattr(ep, f) for f in Episode.__dataclass_fields__},
                      "episode_id": "narrow", "source": "online", "dx_res": np.zeros((len(ep), 3))})


def run_main(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        robot_run.main(list(map(str, argv)))
    return out.getvalue()


class RobotRunMockTests(unittest.TestCase):
    """dry -> base_only -> zero -> train -> eval with --mock, plus the refusals."""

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

    def common(self, log="stage_log.jsonl", run="run"):
        f = self.files
        return ["--mock", "--run", self.root / run, "--calibration", f["port.npz"], "--safety", f["safety.yaml"],
                "--stage-log", self.root / log]

    def log(self, name="stage_log.jsonl"):
        return [json.loads(line) for line in (self.root / name).read_text().splitlines()]

    def test_real_stages_refused_before_any_connection(self):
        f = self.files
        args = ["--run", self.root / "real", "--calibration", self.root / "missing.npz", "--checkpoint-id", "pi"]
        cases = [
            (["dry", "--safety", DEFAULT], "결정 필요"),
            (["base_only", "--safety", f["safety.yaml"]], "--real"),
            (["base_only", "--safety", f["safety.yaml"], "--real"], "allow_real"),
            (["dry", "--safety", f["safety.yaml"], "--real"], "dry"),
            (["base_only", "--safety", write_safety(self.root, approved_by=None), "--real"], "approved_by"),
            (["base_only", "--safety", f["safety.yaml"], "--mock", "--real"], "--mock"),
        ]
        for extra, message in cases:
            with self.subTest(extra=extra), self.assertRaises(SystemExit) as caught:
                run_main(extra[0], *args, *extra[1:])
            self.assertIn(message, str(caught.exception.code))

    def test_stage_order_and_mock_flow(self):
        f, c = self.files, self.common()
        with self.assertRaisesRegex(SystemExit, "dry"):
            run_main("base_only", *c, "--attempts", 1)
        run_main("dry", *c, "--seconds", 1)
        self.assertTrue(self.log()[-1]["passed"])
        self.assertTrue(self.log()[-1]["stop_key_checked"])
        with self.assertRaisesRegex(SystemExit, "base_only"):
            run_main("zero", *c, "--checkpoint", f["init.pt"], "--attempts", 1)
        run_main("base_only", *c, "--attempts", 2, "--mock-verdicts", "1,05")
        entry = self.log()[-1]
        self.assertEqual((entry["passed"], entry["valid"], entry["failure_codes"]), (True, 2, {"F5": 1}))
        cycle = [json.loads(line) for line in (self.root / "run/cycle_log.jsonl").read_text().splitlines()]
        self.assertIn("attempt_s", cycle[-1])
        self.assertIn("reset_s", cycle[-1])
        run_main("zero", *c, "--checkpoint", f["init.pt"], "--attempts", 2)
        entry = self.log()[-1]
        self.assertEqual((entry["passed"], entry["max_residual_q"]), (True, 0.0))
        # A real run never inherits mock records.
        key = dict(entry["key"], mock=False)
        with self.assertRaises(SystemExit):
            robot_run.StageLog(self.root / "stage_log.jsonl").require("base_only", key)

        learner = Path(f["learner"])
        run_main("train", *c, "--learner", learner, "--demos", f["demos"], "--rl-config", f["rl.yaml"],
                 "--episodes", 3, "--mock-verdicts", "1,s,05")
        online = sorted(p.name for p in (self.root / "run/online").glob("*.npz"))
        self.assertEqual(online, ["000001.npz", "000002.npz", "000003.npz"])
        self.assertEqual(sorted(p.name for p in (learner / "online").glob("*.npz")), online)
        self.assertEqual(Episode.load(self.root / "run/online/000002.npz").failure_code, "F8")
        latest = json.loads((learner / "actor/latest.json").read_text())
        self.assertEqual(latest["episodes"], 3)
        cycle = [json.loads(line) for line in (self.root / "run/cycle_log.jsonl").read_text().splitlines()][-3:]
        self.assertTrue(all(r["lag"] <= 1 and "learner_wait_s" in r and "snapshot" in r for r in cycle))
        trained = learner / "actor" / latest["file"]
        self.assertGreater(torch.load(trained, weights_only=True)["learner"]["updates"], 0)
        with self.assertRaisesRegex(SystemExit, "init.pt"):
            run_main("zero", *c, "--checkpoint", trained, "--attempts", 1)
        # The learner resumes from its own checkpoint without republishing.
        service = Service(learner, Path(f["demos"]), device="cpu", config=Path(f["rl.yaml"]), synthetic=True)
        self.assertEqual(service.done, 3)
        run_main("eval", *c, "--learner", learner, "--attempts", 1)
        self.assertEqual(json.loads((learner / "eval_scores.json").read_text()),
                         {latest["file"]: {"success": 1, "valid": 1}})

    def test_ab_is_blind(self):
        from rby1_resfit.tools.ab_assign import plan

        c = self.common("ab_log.jsonl", "abrun")
        for stage in ("dry", "base_only"):
            run_main(stage, *c, *(["--seconds", 1] if stage == "dry" else ["--attempts", 1]))
        run_main("zero", *c, "--checkpoint", self.files["init.pt"], "--attempts", 1)
        plan(self.root / "abplan", 2, 7)
        out = run_main("ab", *c, "--ab-dir", self.root / "abplan", "--checkpoint", self.files["init.pt"])
        self.assertNotIn("residual", out)
        self.assertNotIn("policy", out)
        rows = (self.root / "abrun/ab_runs.csv").read_text().splitlines()
        self.assertEqual(rows[0].split(","), list(robot_run.AB_COLUMNS))
        self.assertEqual(len(rows), 5)
        self.assertNotIn("max_residual_q", self.log("ab_log.jsonl")[-1])


if __name__ == "__main__":
    unittest.main()
