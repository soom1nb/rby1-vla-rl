"""collect() outcome classification. Synthetic kinematics only, no hardware or server."""

import time
import unittest
from dataclasses import replace
from unittest.mock import patch

import numpy as np
import torch

from rby1_resfit.executor.episode_runner import EndAttempt
from rby1_resfit.executor.pi05_client import ChunkPolicy
from rby1_resfit.executor.run import Mock
from rby1_resfit.rl.learner import Learner
from rby1_resfit.safety.checks import Rejected, SystemFault, check
from rby1_resfit.tests import test_integration as fixtures


class Scripted(Mock):
    """Gripper readings (right, left) indexed by the number of commands sent."""

    def __init__(self, model, grips, **kwargs):
        super().__init__(model, **kwargs)
        self.grips = grips

    def observe(self):
        obs = super().observe()
        obs.state[14:] = self.grips[min(self.count, len(self.grips) - 1)]
        return obs


class Collect(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.Integration()
        self.case.setUp()
        self.model = self.case.model

    def test_rejection_after_a_command_is_f8_at_any_timing(self):
        limits = replace(self.case.limits, max_age=0.05)
        calls = []

        def slow(*args, **kwargs):
            calls.append(1)
            if len(calls) == 5:  # post-step feedback of t=0
                time.sleep(0.06)
                raise Rejected("torque/current")
            return check(*args, **kwargs)

        env = Mock(self.model, steps=10)
        self.case.limits = limits
        notes = {}
        with patch("rby1_resfit.executor.episode_runner.check", slow):
            ep = self.case.attempt(env, notes=notes)
        self.assertEqual((env.count, len(ep), ep.failure_code, ep.reward[-1]), (1, 1, "F8", 0))
        self.assertEqual(notes["f8_reason"], "torque/current")
        self.assertTrue(env.stopped)

    def test_overload_overrides_invalid_label(self):
        env = Mock(self.model)
        step = env.step

        def overload(cmd):
            sent, obs, _ = step(cmd)
            return sent, replace(obs, torque=np.full(26, 50.0)), "x"

        env.step = overload
        ep = self.case.attempt(env)
        self.assertEqual((len(ep), ep.failure_code, ep.reward[-1]), (1, "F8", 0))

    def test_rejection_from_step_is_f8_only_after_a_command(self):
        for sent_before, expect in ((0, None), (2, "F8")):
            env = Mock(self.model, steps=10)
            step = env.step

            def refuse(cmd, env=env, step=step, sent_before=sent_before):
                if env.count == sent_before:
                    raise Rejected("watchdog tripped")
                return step(cmd)

            env.step = refuse
            notes = {}
            if expect is None:
                with self.assertRaises(Rejected):
                    self.case.attempt(env, notes=notes)
            else:
                ep = self.case.attempt(env, notes=notes)
                self.assertEqual((len(ep), ep.failure_code), (2, "F8"))
                self.assertEqual(notes["f8_reason"], "watchdog tripped")
            self.assertTrue(env.stopped)

    def test_system_fault_after_a_command_propagates(self):
        env = Mock(self.model, steps=10)
        step = env.step

        def fault(cmd):
            if env.count == 1:
                raise SystemFault("no fresh robot state")
            return step(cmd)

        env.step = fault
        with self.assertRaises(SystemFault):
            self.case.attempt(env)
        self.assertTrue(env.stopped)

    def test_end_attempt_before_send(self):
        for sent_before, label, expect in (
            (0, "success", None),
            (2, "x", None),
            (2, "F3", "F3"),
            (2, "success", "success"),
            (2, "bogus", ValueError),
        ):
            env = Mock(self.model, steps=10)
            step = env.step

            def end(cmd, env=env, step=step, sent_before=sent_before, label=label):
                if env.count == sent_before:
                    raise EndAttempt(label)
                return step(cmd)

            env.step = end
            if expect is ValueError:
                with self.assertRaises(ValueError):
                    self.case.attempt(env)
                continue
            ep = self.case.attempt(env)
            self.assertEqual(env.count, sent_before)
            self.assertTrue(env.stopped)
            if expect is None:
                self.assertIsNone(ep)
            else:
                self.assertEqual((len(ep), ep.failure_code or "success"), (2, expect))
                self.assertEqual(ep.reward[-1], expect == "success")

    def test_zero_rejects_nonzero_before_send(self):
        def wrong(self, state, base, *args, **kwargs):
            return base.copy(), np.ones(3) * 1e-5

        env = Mock(self.model)
        with patch.object(Learner, "act", wrong), self.assertRaisesRegex(Rejected, "Nonzero"):
            self.case.attempt(env, zero_required=True)
        self.assertEqual(env.count, 0)
        self.assertEqual(self.case.attempt(Mock(self.model), zero_required=True).failure_code, "")

    def test_full_task_gate_needs_regrasp_and_restarts_the_chunk(self):
        grips = [(1.0, 0.0)] + [(0.0, 1.0)] * 3 + [(1.0, 0.0)] * 20
        calls = []
        home = Mock(self.model).state

        def infer(*_):
            calls.append(1)
            return np.tile(home, (40, 1))

        self.case.policy = ChunkPolicy(infer, "connector")
        env = Scripted(self.model, grips, steps=12)
        notes = {}
        ep = self.case.attempt(env, mode="eval", full_task=True, notes=notes)
        # Phase 0 at the 3 start reads, phase 1 at commands 1-3, phase 2 then the gate at 4-8.
        self.assertEqual(notes["alignment_step"], 8)
        self.assertEqual(len(calls), 2)
        np.testing.assert_array_equal(ep.chunk_idx, [0] * 8 + [1] * 4)
        self.assertEqual(ep.reward[-1], 1)

    def test_full_task_residual_only_after_gate(self):
        grips = [(1.0, 0.0)] + [(0.0, 1.0)] * 3 + [(1.0, 0.0)] * 20
        agent = Learner(self.case.cfg)
        with torch.no_grad():
            agent.actor[-1].bias.fill_(0.5)
        env = Scripted(self.model, grips, steps=12)
        sent = []
        step = env.step

        def record(cmd):
            sent.append(cmd.copy())
            return step(cmd)

        env.step = record
        notes = {}
        from rby1_resfit.executor.episode_runner import collect

        ep = collect(
            env, self.case.policy, agent, self.model, self.case.port, self.case.limits,
            mode="eval", rng=np.random.default_rng(0), episode_id="full", checkpoint_id="pi05",
            full_task=True, notes=notes,
        )
        start = notes["alignment_step"]
        delta = np.abs(np.stack(sent)[:, 7:14] - ep.base[:-1, 7:14]).max(axis=1)
        self.assertFalse(delta[:start].any())
        self.assertTrue(delta[start:].all())
        self.assertFalse(ep.dx_res[:start].any())

    def test_pickup_codes_only_in_full_task(self):
        grips = [(1.0, 0.0)]
        ep = self.case.attempt(Scripted(self.model, grips, outcome="F0", steps=2), full_task=True, notes=(notes := {}))
        self.assertEqual(ep.failure_code, "F0")
        self.assertIsNone(notes["alignment_step"])
        with self.assertRaises(ValueError):
            self.case.attempt(Mock(self.model, "F1", steps=2))
        ep =self.case.attempt(Scripted(self.model, grips, steps=2), full_task=True, notes=(notes := {}))
        self.assertEqual((ep.reward[-1], ep.failure_code), (1.0, ""))
        self.assertIsNone(notes["alignment_step"])
        with self.assertRaises(ValueError):
            self.case.attempt(Mock(self.model), mode="explore", full_task=True)


if __name__ == "__main__":
    unittest.main()
