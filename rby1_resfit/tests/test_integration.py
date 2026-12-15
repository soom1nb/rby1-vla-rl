import json
import time
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock as Stub
from unittest.mock import patch

import numpy as np
import torch
import yaml

from rby1_resfit.data.precompute_base_actions import convert_episode
from rby1_resfit.data.qa_episodes import JOINTS
from rby1_resfit.executor.episode_runner import collect
from rby1_resfit.executor.kinematics import ModelM, Port, calibrate
from rby1_resfit.executor.pi05_client import ChunkPolicy, Pi05, wrist
from rby1_resfit.executor.run import Mock, mock_setup, shadow, smoke
from rby1_resfit.executor.session import FullTaskPreview, run_attempt
from rby1_resfit.executor.stage_detector import Rule, StageDetector
from rby1_resfit.rl.learner import Learner, LearnerConfig, compose_action
from rby1_resfit.rl.train import Schedule, Trainer, train
from rby1_resfit.safety.checks import Rejected, SystemFault, check


class Integration(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        self.model = ModelM()
        self.env = Mock(self.model)
        self.port, self.limits, self.policy = mock_setup(self.model)
        self.obs = self.env.observe()
        self.state = self.obs.state
        self.q = self.obs.q
        self.cfg = LearnerConfig(embed_dim=16, hidden_dim=32, ensemble_size=2)

    def attempt(self, env, mode="eval", **kwargs):
        return collect(
            env,
            self.policy,
            Learner(self.cfg),
            self.model,
            self.port,
            self.limits,
            mode=mode,
            rng=np.random.default_rng(42),
            episode_id="attempt",
            checkpoint_id="pi05",
            **kwargs,
        )

    def test_model_m_body_jacobian_and_axis_sign(self):
        for delta in (0.0, 0.1, -0.3):
            q = self.q + delta
            T, J = self.model.jacobian(q)
            step = 1e-6
            J_base = np.stack(
                [
                    (self.model.fk(q + e)[:3, 3] - self.model.fk(q - e)[:3, 3]) / (2 * step)
                    for e in np.eye(26)[self.model.left] * step
                ],
                axis=1,
            )
            np.testing.assert_allclose(T[:3, :3] @ J, J_base, atol=1e-8)
        q = self.q
        entered = q.copy()
        entered[17] += 0.02
        approach = np.tile(q, (5, 1))
        end = np.tile(entered, (5, 1))
        port = calibrate(self.model, approach, end)
        pose, inv, R = self.model.features(q, self.state, port)
        np.testing.assert_allclose(pose, 0, atol=1e-6)
        corrected = compose_action(self.state, inv, R, [0.0, 0.0, 0.001], 0.02)
        error = port.error(self.model.fk(self.model.target(q, corrected)))
        np.testing.assert_allclose(error[:3], [0.0, 0.0, 0.001], atol=2e-5)
        with self.assertRaises(ValueError):
            calibrate(self.model, approach, approach)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "calibration.npz"
            port.save(path)
            self.assertEqual(port.id, Port.load(path).id)
            with self.assertRaises(FileExistsError):
                port.save(path)

    def test_camera_shapes_wire_protocol_and_prefix(self):
        images = {
            "front": np.zeros((3, 480, 640), np.float32),
            "left": np.ones((3, 640, 480), np.float32),
            "right": np.zeros((3, 640, 480), np.uint8),
        }
        calls = []

        def request(data):
            obs = data["data"]["observation"]
            self.assertEqual(obs["observation/front_image"].shape, (480, 640, 3))
            self.assertEqual(obs["observation/left_image"].shape, (640, 480, 3))
            self.assertEqual(obs["observation/right_image"].dtype, np.uint8)
            calls.append(1)
            return {"actions": np.repeat(np.arange(40)[:, None], 16, axis=1)}

        with patch.object(Pi05, "_request", side_effect=request):
            policy = ChunkPolicy(Pi05("192.168.0.2"), "insert")
            indices = [policy.action(self.state, images)[0] for _ in range(24)]
            self.assertEqual(indices, list(range(20)) + list(range(4)))
            policy.reset()
            self.assertEqual(policy.action(self.state, images)[0], 0)
        self.assertEqual(len(calls), 3)
        self.assertEqual(wrist(images).shape, (3, 84, 84))
        self.assertTrue((wrist(images) == 255).all())
        with self.assertRaises(ValueError):
            Pi05("0.0.0.0")
        with self.assertRaises(ValueError):
            ChunkPolicy(lambda *_: np.zeros((8, 16)), "invalid").action(self.state, images)

    def test_demo_starts_at_key_and_stops_in_episode(self):
        class Frames(list):
            meta = SimpleNamespace(
                features={key: {"names": JOINTS} for key in ("action", "observation.state")}
            )

        frames = Frames(
            [
                {
                    "episode_index": 7,
                    "frame_index": i,
                    "action": self.state + i * 0.001,
                    "observation.state": self.state,
                    **{"observation.images." + k: v for k, v in self.obs.images.items()},
                }
                for i in range(25)
            ]
        )
        meta = {
            "episode_index": 7,
            "demo_type": "full",
            "keys": [],
            "mock": False,
            "outcome": "success",
            "success": True,
            "robot_model": "m",
            "robot_version": "1.2",
            "insert_hand": "left",
            "num_frames": 25,
            "align_start_frame": 3,
            "fps": 30,
            "task": "connector",
        }
        infer = Stub(return_value=np.tile(self.state, (40, 1)))
        args = frames, meta, np.tile(self.q, (25, 1)), self.model, self.port, infer, "pi05"
        ep, auto, errors = convert_episode(*args)
        self.assertEqual((len(ep), len(ep.state), auto, infer.call_count), (21, 22, None, 2))  # no regrasp in this fixture
        infer.reset_mock()
        frames_regrasp = [dict(f) for f in frames]
        for i, grips in enumerate([(1.0, 0.0)] * 3 + [(0.0, 1.0)] * 3 + [(1.0, 0.0)] * 19):
            state = np.array(frames[i]["observation.state"], copy=True)
            state[14:] = grips
            frames_regrasp[i]["observation.state"] = state
        frames_regrasp = Frames(frames_regrasp)
        ep2, auto, _ = convert_episode(frames_regrasp, *args[1:], rotation_axes=(2,))
        self.assertEqual(auto, 10)  # phases end at frames 2, 5, 8; the gate needs n_on more readings
        self.assertEqual(ep2.jpinv.shape[-1], 4)
        infer.reset_mock()
        self.assertEqual(errors.shape, (21, 3))
        np.testing.assert_array_equal(ep.action[-1], frames[23]["action"])
        np.testing.assert_array_equal(ep.reward, [0] * 20 + [1])
        infer.reset_mock()
        convert_episode(frames, dict(meta, align_start_frame=4), *args[2:])
        self.assertEqual(infer.call_count, 1)  # 21 observations, 20 commands
        frames[24]["episode_index"] = 8
        with self.assertRaises(ValueError):
            convert_episode(*args)
        meta["mock"] = True
        with self.assertRaises(ValueError):
            convert_episode(*args)

    def test_gate_hysteresis_and_failure_latch(self):
        gate = StageDetector()
        self.assertEqual([gate.update(self.state, np.zeros(3)) for _ in range(3)], [False, False, True])
        for _ in range(4):
            self.assertTrue(gate.update(self.state, [0.09, 0.0, 0.0]))
        self.assertFalse(gate.update(self.state, [0.09, 0.0, 0.0]))
        self.assertEqual(gate.failure, "F4")
        self.assertFalse(any(gate.update(self.state, np.zeros(3)) for _ in range(10)))

    def test_gate_detects_drop_when_empty_threshold_is_set(self):
        rule = Rule(empty=0.05)
        held, empty = self.state.copy(), self.state.copy()
        held[15], empty[15] = 0.2, 0.0
        gate = StageDetector(rule)
        self.assertFalse(any(gate.update(empty, np.zeros(3)) for _ in range(5)))
        self.assertEqual([gate.update(held, np.zeros(3)) for _ in range(3)], [False, False, True])
        self.assertEqual([gate.update(empty, np.zeros(3)) for _ in range(5)], [True] * 4 + [False])
        self.assertEqual(gate.failure, "F2")
        # Disabled by default: a fully closed reading still counts as holding.
        self.assertTrue(Rule().holding(0.0))
        with self.assertRaises(ValueError):
            Rule(empty=0.3)

    def test_limit_stop_after_a_command_is_recorded_as_f8(self):
        chunk = np.tile(self.state, (40, 1))
        chunk[1:, 7] += 1.5  # second target jumps past the step limit
        self.policy = ChunkPolicy(lambda *_: chunk.copy(), "mock left insertion")
        env = Mock(self.model, steps=10)
        ep = self.attempt(env, mode="base_only")
        self.assertTrue(env.stopped)
        self.assertEqual((env.count, len(ep), ep.failure_code), (1, 1, "F8"))
        self.assertTrue(ep.terminated)
        self.assertFalse(ep.reward.any())
        np.testing.assert_array_equal(ep.base[-1], chunk[1])

    def test_system_fault_mid_episode_is_discarded_and_limit_is_f8(self):
        real_check = check
        for error, expect_f8 in ((SystemFault("stale"), False), (Rejected("workspace"), True)):
            calls = []

            def flaky(*args, error=error, calls=calls, **kwargs):
                calls.append(1)
                # 3 start checks, pre/post-step of t=0, then pre-step of t=1.
                if len(calls) == 6:
                    raise error
                return real_check(*args, **kwargs)

            env = Mock(self.model, steps=10)
            with patch("rby1_resfit.executor.episode_runner.check", flaky):
                if expect_f8:
                    ep = self.attempt(env)
                    self.assertEqual((len(ep), ep.failure_code), (1, "F8"))
                else:
                    with self.assertRaises(SystemFault):
                        self.attempt(env)
            self.assertTrue(env.stopped)
            self.assertEqual(env.count, 1)

    def test_over_insertion_margin_is_an_explicit_limit(self):
        _, inverse, R = self.model.features(self.q, self.state, self.port)
        limits = replace(self.limits, port_speed=10.0)

        def push(depth, margin):
            target = compose_action(self.state, inverse, R, [0.0, 0.0, depth], 1.0)
            check(
                self.model,
                self.port,
                self.obs,
                self.state,
                target,
                replace(limits, over_insertion=margin),
                age=0.0,
                pause=0.0,
            )

        push(0.015, 0.002)  # port depth is 0.02 in the mock fixture
        with self.assertRaisesRegex(Rejected, "workspace"):
            push(0.03, 0.002)
        push(0.03, 0.015)
        with self.assertRaises(ValueError):
            replace(limits, over_insertion=0.0)

    def test_applied_action_and_timeout(self):
        orig = self.env.step

        def apply(command):
            command[8] += 0.0001
            return orig(command)

        self.env.step = apply
        ep = self.attempt(self.env, mode="base_only", max_steps=2)
        self.assertTrue(self.env.stopped)
        self.assertTrue(ep.truncated)
        self.assertEqual(ep.failure_code, "F7")
        np.testing.assert_allclose(ep.action[:, 8] - ep.base[:-1, 8], 0.0001, atol=1e-7)
        self.assertFalse(ep.reward.any())
        self.assertIsNone(self.attempt(Mock(self.model, "x")))
        env = Mock(self.model, steps=6)
        original = env.step

        def release(cmd):
            result, obs, _ = original(cmd)
            obs.state[-1] = 1.0
            return result, obs, ""

        env.step = release
        self.assertEqual(self.attempt(env).failure_code, "F2")

    def test_safety_and_stop_on_exception(self):
        for changed in (
            {"current": np.full(26, 10.0)},
            {"torque": np.full(26, 10.0)},
            {"gravity": np.full(26, np.nan)},
        ):
            with self.assertRaises(ValueError):
                check(
                    self.model,
                    self.port,
                    replace(self.obs, **changed),
                    self.state,
                    self.state,
                    self.limits,
                    age=0.01,
                    pause=0.02,
                )
        for dt, pause in ((-1, 0), (10, 0), (0, 2)):
            with self.assertRaises(Rejected):
                check(
                    self.model, self.port, self.obs, self.state, self.state, self.limits, age=dt, pause=pause
                )
        self.env.observe = lambda: replace(self.obs, timestamp=time.monotonic(), current=np.full(26, 10.0))
        with self.assertRaises(Rejected):
            self.attempt(self.env)
        self.assertTrue(self.env.stopped)
        self.assertEqual(self.env.count, 0)

    def test_real_requires_matching_flags_and_watchdog(self):
        self.env.is_mock = False
        with self.assertRaises(Rejected):
            self.attempt(self.env)
        self.env.allow_real = False
        with self.assertRaises(Rejected):
            self.attempt(self.env, real=True)
        self.assertEqual(self.env.count, 0)

    def test_unsafe_feedback_overrides_success_and_bad_start_is_rejected(self):
        original = self.env.step

        def overloaded(cmd):
            sent, obs, _ = original(cmd)
            return sent, replace(obs, torque=np.full(26, 50.0)), "success"

        self.env.step = overloaded
        ep = self.attempt(self.env)
        self.assertEqual(ep.failure_code, "F8")
        self.assertEqual(ep.reward[-1], 0)
        env = Mock(self.model)
        env.observe = lambda: self.obs
        with self.assertRaises(Rejected):
            self.attempt(env)
        self.assertEqual(env.count, 0)

    def test_wrong_checkpoint_or_evaluation_cannot_enter_replay(self):
        client = Pi05(checkpoint_id="expected")
        with (
            patch.object(Pi05, "_request", side_effect=[True, {"checkpoint_id": "other"}]),
            self.assertRaises(ConnectionError),
        ):
            client.ping()
        ep = self.attempt(Mock(self.model))
        trainer = Trainer([replace(ep, source="demo", dx_res=None)], self.cfg, Schedule())
        with self.assertRaises(ValueError):
            trainer.add(replace(ep, source="evaluation", episode_id="held_out"))

    def test_no_correction_zero_init_nonzero_only_left(self):
        for mode in ("base_only", "eval", "warmup", "explore"):
            ep = self.attempt(Mock(self.model), mode=mode)
            self.assertEqual((ep.source, ep.weights_version), ("mock", 0))
            delta = ep.action - ep.base[:-1]
            self.assertFalse(delta[:, :7].any() or delta[:, 14:].any())
            self.assertEqual(bool(delta[:, 7:14].any()), mode in ("warmup", "explore"))
        with self.assertRaises(ValueError):
            Trainer([ep], self.cfg, Schedule())

    def test_train_resume_identical_and_shadow(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            demos, online = home / "demos", home / "online"
            demo = replace(
                self.attempt(Mock(self.model)), source="demo", dx_res=None, episode_id="demo_000013"
            )
            demo.save(demos / "demo_000013.npz")
            (demos / "manifest.json").write_text(
                json.dumps(
                    {
                        "checkpoint_id": "pi05",
                        "calibration_id": self.port.id,
                        "task": "connector",
                        "prefix": 20,
                        "episodes": [{"id": demo.episode_id, "transitions": len(demo)}],
                    }
                )
            )
            cfg = home / "small.yaml"
            cfg.write_text(
                yaml.safe_dump(
                    {
                        "learner": {"embed_dim": 16, "hidden_dim": 32, "ensemble_size": 2},
                        "training": {
                            "batch_size": 4,
                            "learning_starts": 4,
                            "critic_warmup": 1,
                            "utd": 1,
                            "capacity": 100,
                        },
                    }
                )
            )
            ep = self.attempt(Mock(self.model, "F5"), mode="warmup")
            replace(ep, source="online").save(online / "0001.npz")
            first = train(demos, online, home / "one.pt", config=cfg)
            self.assertEqual(first.learner.updates, 2)
            ep2 = self.attempt(Mock(self.model), mode="explore")
            replace(ep2, episode_id="two", source="online").save(online / "0002.npz")
            resumed = train(demos, online, home / "two.pt", config=cfg, resume=home / "one.pt")
            full = train(demos, online, home / "full.pt", config=cfg)
            for a, b in zip(
                full.learner.critics.parameters(), resumed.learner.critics.parameters(), strict=True
            ):
                torch.testing.assert_close(a, b, rtol=0.0, atol=0.0)
            self.assertEqual(resumed.learner.updates, 7)
            self.assertFalse(
                shadow(home / "two.pt", demos / "demo_000013.npz", home / "result.npz")[
                    "other_channels_changed"
                ]
            )
            with self.assertRaises(FileExistsError):
                train(demos, online, home / "one.pt", config=cfg)
            (online / "0001.npz").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "content changed"):
                train(demos, online, home / "bad.pt", config=cfg, resume=home / "one.pt")

    def test_full_task_reset_and_terminal(self):
        agent = Learner(self.cfg)
        with torch.no_grad():
            agent.actor[-1].bias.fill_(0.5)
        infer = Stub(wraps=self.policy.infer)
        preview = FullTaskPreview(self.model, self.port, ChunkPolicy(infer, "connector"), agent)
        for grips in [(1., 0.)] * 3 + [(0., 1.)] * 3 + [(1., 0.)] * 4:
            state = self.obs.state.copy()
            state[14:] = grips
            base, command, dx = preview.propose(replace(self.obs, state=state))
            np.testing.assert_array_equal(command, base)
            self.assertFalse(dx.any())
        base, command, dx = preview.propose(self.obs)
        self.assertEqual(infer.call_count, 2)
        self.assertTrue(dx.any())
        self.assertTrue((command[7:14] != base[7:14]).any())
        self.assertIsNone(preview.propose(self.obs, terminal=True))
        self.assertIsNone(preview.propose(self.obs))

    def test_smoke(self):
        with TemporaryDirectory() as d:
            result = smoke(Path(d) / "smoke")
            self.assertEqual((result["steps"], result["updates"]), (10, 21))
            self.assertFalse(result["other_channels_changed"])
            path = Path(d) / "trial.npz"
            ep = run_attempt(
                self.env,
                self.model,
                self.port,
                self.limits,
                self.policy.infer,
                "mock left insertion",
                checkpoint=Path(d) / "smoke/mock.pt",
                output=path,
                seed=22,
            )
            self.assertEqual((ep.source, ep.weights_version), ("mock", 21))
            self.assertTrue(path.exists())
