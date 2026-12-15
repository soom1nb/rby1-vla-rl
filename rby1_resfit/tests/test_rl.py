"""CPU-only tests for RB-Y1 port-frame residuals, replay and TD3 updates."""

import io
import json
import unittest
from dataclasses import fields, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import torch
import yaml

from rby1_resfit.rl.learner import Learner, LearnerConfig, Statistics, compose_action
from rby1_resfit.rl.replay import Episode, Replay, mixed_batch


def make_episode(t=5, start=0, failure=""):
    frames = np.arange(start, start + t + 1)
    angle = frames * 0.1
    c, s = np.cos(angle), np.sin(angle)
    rotation = np.tile(np.eye(3), (t + 1, 1, 1))
    rotation[:, 0, 0] = rotation[:, 1, 1] = c
    rotation[:, 0, 1], rotation[:, 1, 0] = -s, s
    base = frames[:, None] * 0.01 + np.arange(16) * 0.001
    return Episode(
        state=np.repeat(frames[:, None], 16, axis=1),
        base=base,
        action=base[:-1] + 0.02,
        reward=[0] * (t - 1) + [int(not failure)],
        terminated=failure != "F7",
        truncated=failure == "F7",
        images=np.broadcast_to(frames.astype(np.uint8)[:, None, None, None], (t + 1, 3, 84, 84)),
        pose_error=np.repeat(frames[:, None], 6, axis=1) * 0.002,
        jpinv=np.eye(7, 3)[None] * (frames + 1)[:, None, None],
        rotation=rotation,
        checkpoint_id="pi-05",
        episode_id=f"trial-{start}",
        failure_code=failure,
        calibration_id="bench-a",
        weights_version=123,
    )


def inputs(ep):
    return ep.state[0], ep.base[0], ep.images[0], ep.pose_error[0], ep.jpinv[0], ep.rotation[0]


def make_agent(stats=None, **kwargs):
    cfg = {"hidden_dim": 32, "embed_dim": 16, "ensemble_size": 4}
    cfg.update(kwargs)
    return Learner(LearnerConfig(**cfg), stats=stats)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(3)

    def test_atomic_save_and_typed_npz(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "trial" / "one.npz"
            ep = replace(make_episode(failure="F7"), chunk_idx=np.arange(5), dx_res=np.zeros((5, 3)))
            ep.save(path)
            with self.assertRaises(FileExistsError):
                make_episode().save(path)
            clone = Episode.load(path)
            for field in fields(ep):
                np.testing.assert_array_equal(getattr(ep, field.name), getattr(clone, field.name))
            self.assertIs(type(clone.episode_id), str)
            self.assertIs(type(clone.weights_version), int)
            self.assertEqual(clone.weights_version, 123)
            self.assertEqual(clone.action.dtype, np.float32)
            demo = make_episode()
            demo_path = path.with_name("demo.npz")
            demo.save(demo_path)
            self.assertIsNone(Episode.load(demo_path).dx_res)

    def test_invalid_or_unsafe_archives_rejected(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "bad.npz"
            ep = make_episode()
            data = {f.name: getattr(ep, f.name) for f in fields(ep) if getattr(ep, f.name) is not None}
            data["state"] = np.array([None], object)
            np.savez(path, **data)
            with self.assertRaisesRegex(ValueError, "allow_pickle"):
                Episode.load(path)
            np.savez(path, reward=[])
            with self.assertRaises(ValueError):
                Episode.load(path)

    def test_only_valid_complete_episodes(self):
        ep = make_episode()
        invalid = [
            {"terminated": False},
            {"truncated": True},
            {"terminated": 1},
            {"terminated": False, "truncated": True},
            {"episode_id": ""},
            {"state": ep.state[:-1]},
            {"base": ep.base[:, :-1]},
            {"action": np.full((5, 16), np.inf)},
            {"state": np.full((6, 16), np.nan)},
            {"reward": [0, 1, 0, 0, 0]},
            {"reward": [0, 0, 0, 0, 2]},
            {"images": ep.images.astype(float)},
            {"images": ep.images[:-1]},
            {"jpinv": ep.jpinv[:-1]},
            {"rotation": -ep.rotation},
            {"failure_code": "x", "reward": np.zeros(5)},
            {"failure_code": "F8"},
            {"failure_code": "F7", "reward": np.zeros(5)},
            {"weights_version": 1.5},
            {"dx_res": np.zeros((5, 7))},
            {"chunk_idx": [0, 0, 0, 0, -1]},
        ]
        for bad in invalid:
            with self.subTest(keys=list(bad)), self.assertRaises(ValueError):
                replace(ep, **bad)
        state = ep.state.copy()
        snapshot = replace(ep, state=state)
        state[0] = 12
        self.assertEqual(snapshot.state[0, 0], 0)
        with self.assertRaises(ValueError):
            snapshot.state[0, 0] = 1

    def test_n_step_geometry_and_timeouts_use_actual_end_frame(self):
        memory = Replay(10, gamma=0.5)
        for ep in (make_episode(4), make_episode(2, 30, "F7"), make_episode(1, 60, "F4")):
            memory.add(ep)
        batch = memory.sample(100, self.rng)
        expected = {
            # start -> next frame, discounted sparse reward, bootstrap multiplier
            0: (3, 0, 0.125),
            1: (4, 0.25, 0),
            2: (4, 0.5, 0),
            3: (4, 1, 0),
            30: (32, 0, 0),
            31: (32, 0, 0),
            60: (61, 0, 0),
        }
        starts = batch["state"][:, 0]
        self.assertSetEqual(set(starts), set(expected))
        future, rewards, discounts = np.array([expected[s] for s in starts]).T
        np.testing.assert_array_equal(batch["reward"], rewards)
        np.testing.assert_array_equal(batch["discount"], discounts)
        np.testing.assert_allclose(batch["action"][:, 0], starts * 0.01 + 0.02)
        for prefix, steps in (("", starts), ("next_", future)):
            np.testing.assert_array_equal(batch[prefix + "state"][:, 0], steps)
            np.testing.assert_array_equal(batch[prefix + "images"][:, 2, 5, 1], steps)
            np.testing.assert_array_equal(batch[prefix + "jpinv"][:, 0, 0], steps + 1)
            np.testing.assert_allclose(batch[prefix + "rotation"][:, 1, 0], np.sin(steps * 0.1), atol=1e-6)
            np.testing.assert_allclose(batch[prefix + "base"][:, 0], steps * 0.01)
            np.testing.assert_allclose(batch[prefix + "pose_error"][:, 1], steps * 0.002)

    def test_fifo_partial_and_oversized_episodes(self):
        replay = Replay(4)
        replay.add(make_episode(2))
        replay.add(make_episode(3, 10))
        self.assertEqual(len(replay), 4)
        self.assertEqual(set(replay.sample(100, self.rng)["state"][:, 0]), {1, 10, 11, 12})
        replay.add(replace(make_episode(9, 20), dx_res=np.zeros((9, 3)), chunk_idx=np.arange(9)))
        self.assertEqual(len(replay), 4)
        self.assertEqual(set(replay.sample(100, self.rng)["state"][:, 0]), {25, 26, 27, 28})

    def test_symmetric_sampling_same_checkpoint_and_calibration(self):
        offline, online = Replay(50), Replay(10)
        offline.add(make_episode(30))
        with self.assertRaises(ValueError):
            mixed_batch(offline, online, 4, self.rng)
        online.add(make_episode(1, 40, "F5"))
        batch = mixed_batch(offline, online, 12, self.rng)
        self.assertEqual(np.count_nonzero(batch["state"][:, 0] == 40), 6)
        with self.assertRaises(ValueError):
            mixed_batch(offline, online, 3, self.rng)
        other = Replay(50)
        foreign = replace(make_episode(), checkpoint_id="other")
        other.add(foreign)
        with self.assertRaises(ValueError):
            online.add(foreign)
        with self.assertRaises(ValueError):
            mixed_batch(other, online, 4, self.rng)
        with self.assertRaises(ValueError):
            offline.add(replace(make_episode(), calibration_id="different"))


class LearnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(1)

    def setUp(self):
        self.addCleanup(torch.set_rng_state, torch.get_rng_state())
        torch.manual_seed(5678)
        self.ep = make_episode()
        mem = Replay(20)
        mem.add(self.ep)
        self.batch = mem.sample(5, np.random.default_rng(17))

    def test_port_rotation_left_arm_only_and_joint_clipping(self):
        base = np.linspace(-0.1, 0.1, 16, dtype=np.float32)
        rotation = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]])
        jac = np.eye(7, 3)
        jac[0, 0] = 100
        cmd = compose_action(base, jac, rotation, [0.002, -0.001, 0.003], 0.02)
        expected = base.copy()
        expected[7:10] += [0.02, -0.001, -0.002]
        np.testing.assert_allclose(cmd, expected, atol=1e-8)
        np.testing.assert_array_equal(cmd[:7], base[:7])
        np.testing.assert_array_equal(cmd[14:], base[14:])
        with self.assertRaises(ValueError):
            compose_action(base, jac, -rotation, [0, 0, 0], 0.02)

    def test_actor_eval_warmup_exploration_and_invalid_mode(self):
        agent = make_agent()
        obs = inputs(self.ep)
        base = self.ep.base[0]
        deterministic, dx = agent.act(*obs)
        np.testing.assert_array_equal(deterministic, base)
        np.testing.assert_array_equal(dx, np.zeros(3))
        scales = np.asarray(agent.config.action_scale, np.float32)
        for mode, factor in (("warmup", 0.5), ("explore", 1.0)):
            with self.assertRaises(ValueError):
                agent.act(*obs, mode=mode)
            cmd, dx = agent.act(*obs, mode=mode, rng=np.random.default_rng(5))
            self.assertTrue((abs(dx) <= factor * scales).all())
            self.assertTrue(np.any(dx))
            np.testing.assert_array_equal(cmd[:7], base[:7])
            np.testing.assert_array_equal(cmd[14:], base[14:])
            np.testing.assert_allclose(cmd[7:10], base[7:10] + dx)
        with self.assertRaises(ValueError):
            agent.act(*obs, mode="typo")
        with torch.no_grad():
            agent.actor[-1].bias.fill_(100)
        cmd, dx = agent.act(*obs)
        np.testing.assert_array_equal(dx, scales)
        np.testing.assert_array_equal(cmd, agent.act(*obs)[0])

    def test_demo_normalization_and_applied_left_command(self):
        stats = Statistics.fit([self.ep])
        with self.assertRaises(ValueError):
            Statistics.fit([make_episode(failure="F2")])
        with self.assertRaises(ValueError):
            Statistics.fit([])
        agent = make_agent(stats)
        seen = {}

        def capture(module, args):
            seen["features"], seen["left"] = (x.detach().numpy() for x in args)

        hook = agent.critics.register_forward_pre_hook(capture)
        self.addCleanup(hook.remove)
        b = self.batch
        agent.update(b)

        def norm(array):
            return np.clip((array - stats.action_center) / stats.action_half_range, -1, 1)

        np.testing.assert_allclose(seen["features"][:, -16:], norm(b["base"]), atol=1e-6)
        # Position spread (2.8 mm) is kept; the tiny rotation spread hits its floor.
        np.testing.assert_allclose(stats.pose_std[:3], 0.002 * np.sqrt(2), rtol=1e-5)
        np.testing.assert_allclose(stats.pose_std[3:], 0.01)
        np.testing.assert_allclose(
            seen["features"][:, -22:-16],
            (b["pose_error"] - stats.pose_mean) / stats.pose_std,
            rtol=1e-5,
            atol=1e-5,
        )
        np.testing.assert_allclose(
            seen["features"][:, -38:-22], (b["state"] - stats.state_mean) / stats.state_std
        )
        np.testing.assert_allclose(seen["left"], norm(b["action"])[:, 7:14], atol=1e-6)

    def test_critic_warmup_delay_polyak_and_encoder_learning(self):
        agent = make_agent(policy_delay=2)
        before = agent.encoder.patchify[0].weight.detach().clone()
        initial_q = agent.critics.heads[0][0].weight.detach().clone()
        self.assertNotIn("actor_loss", agent.update(self.batch, critic_only=True))
        self.assertFalse(torch.equal(before, agent.encoder.patchify[0].weight))
        updated_q = agent.critics.heads[0][0].weight
        self.assertFalse(torch.equal(initial_q, updated_q))
        torch.testing.assert_close(
            agent.target_critics.heads[0][0].weight, initial_q.lerp(updated_q, agent.config.tau)
        )
        self.assertNotIn("actor_loss", agent.update(self.batch))
        np.testing.assert_array_equal(agent.act(*inputs(self.ep))[0], self.ep.base[0])
        self.assertIn("actor_loss", agent.update(self.batch))
        self.assertTrue(torch.count_nonzero(agent.actor[-1].weight))
        torch.testing.assert_close(agent.target_actor[-1].weight, agent.actor[-1].weight * agent.config.tau)
        for net in (agent.target_critics, agent.target_actor, agent.target_encoder):
            self.assertTrue(all(p.grad is None for p in net.parameters()))

    def test_actor_gradients_require_nonzero_left_jacobian(self):
        agent = make_agent(policy_delay=1)
        self.batch["jpinv"].fill(0)
        agent.update(self.batch)
        self.assertFalse(torch.count_nonzero(agent.actor[-1].weight))
        # No actor-to-encoder gradient. Only the critic value loss reached it.
        self.assertTrue(torch.count_nonzero(agent.encoder.patchify[0].weight.grad))

    def test_redq_min_subset_and_target_action_at_next_geometry(self):
        agent = make_agent(target_noise=0)
        with torch.no_grad():
            for critic, value in zip(agent.target_critics.heads, (-9, 3, 2, 7), strict=True):
                critic[-1].weight.zero_()
                critic[-1].bias.fill_(value)
            agent.target_actor[-1].bias.fill_(100)
        seen = {}
        hook = agent.target_critics.register_forward_pre_hook(
            lambda _, args: seen.update(left=args[1].detach().numpy())
        )
        self.addCleanup(hook.remove)
        b = self.batch
        with patch("torch.randperm", return_value=torch.tensor([2, 3, 0, 1])):
            stats = agent.update(b)
        expected = b["reward"] + b["discount"] * 2
        self.assertAlmostEqual(stats["target_mean"], float(expected.mean()), places=6)
        left = [
            compose_action(base, jac, rot, agent.config.action_scale, agent.config.clip_q)[7:14]
            for base, jac, rot in zip(b["next_base"], b["next_jpinv"], b["next_rotation"], strict=True)
        ]
        np.testing.assert_allclose(seen["left"], left, atol=1e-7)

    def test_actor_mean_and_clipped_target_smoothing(self):
        agent = make_agent(policy_delay=1, target_noise=2.0, noise_clip=0.25)
        with torch.no_grad():
            for critic, value in zip(agent.critics.heads, (1, 2, 3, 6), strict=True):
                critic[-1].weight.zero_()
                critic[-1].bias.fill_(value)
        with patch.object(agent.critic_opt, "step"):
            stats = agent.update(self.batch)
        self.assertAlmostEqual(stats["actor_loss"], -3.0)
        tensors = agent._inputs(self.batch, 5)
        with patch("torch.randn_like", side_effect=torch.ones_like):
            _, dx, _ = agent._policy_action(*tensors, target=True)
        torch.testing.assert_close(dx, torch.tensor(agent.config.action_scale).expand(5, -1) * 0.25)

    def test_checkpoint_resumes_stats_optimizers_and_schedule(self):
        original = make_agent(Statistics.fit([self.ep]), policy_delay=2)
        original.update(self.batch, critic_only=True)
        original.update(self.batch)
        file = io.BytesIO()
        torch.save(original.state_dict(), file)
        file.seek(0)
        restored = Learner.from_state_dict(torch.load(file, weights_only=True))
        self.assertEqual(restored.updates, 2)
        self.assertEqual(restored.warmup_updates, 1)
        self.assertEqual(restored.stats, original.stats)
        rng_state = torch.get_rng_state()
        stats = original.update(self.batch)
        torch.set_rng_state(rng_state)
        self.assertEqual(restored.update(self.batch), stats)
        for key in ("actor", "target_actor", "critics", "target_critics", "encoder", "target_encoder"):
            torch.testing.assert_close(original.state_dict()[key], restored.state_dict()[key])
        legacy = original.state_dict()
        legacy["stats"] = {k: v for k, v in legacy["stats"].items() if not k.startswith("pose")}
        with self.assertRaisesRegex(ValueError, "normalization format"):
            Learner.from_state_dict(legacy)

    def test_critic_heads_see_action_directly(self):
        # A change in the 7D command must reach every head without the trunk.
        agent = make_agent()
        x = torch.zeros(1, agent.config.embed_dim + 38)
        left = torch.zeros(1, 7, requires_grad=True)
        with torch.no_grad():
            for module in agent.critics.trunk:
                if isinstance(module, torch.nn.Linear):
                    module.weight.zero_()
        agent.critics(x, left).sum().backward()
        self.assertTrue(torch.count_nonzero(left.grad))

    def test_invalid_config_and_inputs_rejected(self):
        for options in (
            {"action_scale": [0, 0, 0]},
            {"clip_q": np.nan},
            {"subset_size": 11},
            {"policy_delay": 0},
            {"tau": -1},
            {"actor_lr": np.inf},
            {"embed_dim": 5},
        ):
            with self.assertRaises(ValueError):
                LearnerConfig(**options)
        agent = make_agent()
        obs = list(inputs(self.ep))
        obs[2] = np.zeros((3, 3, 84, 84), dtype=np.uint8)
        with self.assertRaises(ValueError):
            agent.act(*obs)
        self.batch["next_jpinv"][0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            agent.update(self.batch)
        self.assertEqual(agent.updates, 0)


class RotationResidualTests(unittest.TestCase):
    """From review-fixes a6cdec3 test_executor.RotationResidualTests (rotation flag, default off)."""

    def setUp(self):
        from rby1_resfit.executor.kinematics import ModelM
        from rby1_resfit.executor.run import Mock, mock_setup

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
        self.assertEqual((LearnerConfig().rotation_axes, LearnerConfig().width), ((), 3))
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
        wide = replace(ep, jpinv=np.eye(7, 5)[None].repeat(len(ep) + 1, 0) * 0.5, dx_res=np.zeros((len(ep), 5)),
                       source="online")
        self.assertEqual(wide.width, 5)
        agent = Learner(cfg)
        _, dx = agent.act(*inputs(wide), mode="explore", rng=np.random.default_rng(1))
        self.assertEqual(dx.shape, (5,))
        self.assertTrue(np.all(np.abs(dx) <= np.array(cfg.scale) + 1e-8))
        memory = Replay(20)
        memory.add(wide)
        self.assertIn("critic_loss", agent.update(memory.sample(4, np.random.default_rng(2))))
        with self.assertRaises(ValueError):
            memory.add(replace(ep, episode_id="narrow", source="online", dx_res=np.zeros((len(ep), 3))))
        with self.assertRaises(ValueError):
            Learner(LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=2)).act(*inputs(wide))


class SnapshotAndResumeTests(unittest.TestCase):
    """feature/resfit-live-evaluation 6632c14 additions: inference-only actor, F0/F1, alignment rule binding."""

    def setUp(self):
        torch.set_num_threads(1)
        self.cfg = LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=2)

    def test_actor_snapshot_has_no_critic_and_acts_like_the_learner(self):
        learner = Learner(self.cfg, stats=Statistics.fit([replace(make_episode(), source="demo")]))
        snapshot = Learner.from_actor_state(learner.actor_state_dict())
        self.assertFalse(hasattr(snapshot, "critics") or hasattr(snapshot, "critic_opt"))
        ep = make_episode()
        np.testing.assert_array_equal(snapshot.act(*inputs(ep))[0], learner.act(*inputs(ep))[0])
        with self.assertRaises(RuntimeError):
            snapshot.update({"state": np.zeros((2, 16))})

    def test_pre_alignment_codes_only_for_full_task_sources(self):
        for source in ("evaluation", "mock"):
            for code in ("F0", "F1"):
                self.assertEqual(replace(make_episode(failure="F2"), source=source, failure_code=code).failure_code, code)
        for source in ("online", "demo"):
            with self.assertRaises(ValueError):
                replace(make_episode(failure="F2"), source=source, failure_code="F0")

    def test_resume_refuses_other_alignment_rule_and_task(self):
        from rby1_resfit.rl.train import PREFIX, ingest, prepare

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            demos, online = root / "demos", root / "online"
            demos.mkdir()
            online.mkdir()
            items = []
            for i in range(2):
                ep = replace(make_episode(start=i), source="mock", episode_id=f"demo_{i:06d}",
                             chunk_idx=np.arange(5) // PREFIX)
                ep.save(demos / f"demo_{i:06d}.npz")
                items.append({"id": ep.episode_id, "transitions": len(ep)})
            rule = {"close": 0.3, "opened": 0.7}
            manifest = {"prefix": PREFIX, "episodes": items, "task": "insert", "checkpoint_id": "pi-05",
                        "calibration_id": "bench-a", "alignment_rule": rule, "rotation_axes": []}
            (demos / "manifest.json").write_text(json.dumps(manifest))
            config = root / "rl.yaml"
            config.write_text(yaml.safe_dump({
                "learner": {"hidden_dim": 32, "embed_dim": 16, "ensemble_size": 2},
                "training": {"batch_size": 4, "capacity": 100, "learning_starts": 10, "critic_warmup": 2}}))
            trainer, demo_hash, _ = prepare(demos, online, config=config, synthetic=True)
            self.assertEqual((trainer.alignment_rule, trainer.task), (rule, "insert"))
            trainer.save(root / "ckpt.pt", demo_hash)
            prepare(demos, online, config=config, synthetic=True, resume=root / "ckpt.pt")
            for key, value in (("alignment_rule", {"close": 0.4, "opened": 0.7}), ("task", "other")):
                data = torch.load(root / "ckpt.pt", weights_only=True)
                data[key] = value
                torch.save(data, root / f"{key}.pt")
                with self.assertRaises(ValueError, msg=key):
                    prepare(demos, online, config=config, synthetic=True, resume=root / f"{key}.pt")
            trial = replace(make_episode(start=9), source="mock", episode_id="000002", chunk_idx=np.arange(5) // PREFIX)
            trial.save(online / "000001.npz")
            with self.assertRaisesRegex(ValueError, "episode number"):
                ingest(trainer, online / "000001.npz", 0, [], numbered=True)
