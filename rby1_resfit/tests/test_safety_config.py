"""safety.yaml loader: undecided values refused, fixed hold time, stage thresholds, reset limits."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from rby1_resfit.rl.learner import LearnerConfig
from rby1_resfit.safety.config import DEFAULT, Incomplete, load_safety, mock_values


def write_safety(folder: Path, **changes) -> Path:
    raw = mock_values()
    for dotted, value in changes.items():
        node = raw
        *parents, leaf = dotted.split(".")
        for name in parents:
            node = node[name]
        node[leaf] = value
    path = folder / f"safety_{len(list(folder.glob('safety_*.yaml')))}.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


class SafetyFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name)

    def test_repository_file_is_undecided_and_refused(self):
        with self.assertRaises(Incomplete) as caught:
            load_safety(DEFAULT)
        missing = caught.exception.missing
        for key in ("limits.torque_nm.right", "gate.empty", "reset.ready_q.left", "reset.max_joint_speed_rad_s"):
            self.assertIn(key, missing)
        self.assertNotIn("hold.hold_time_s", missing)
        self.assertFalse(any(m.startswith("stages.") for m in missing))

    def test_repository_hold_and_stages_are_the_approved_values(self):
        raw = yaml.safe_load(DEFAULT.read_text())
        self.assertEqual(raw["hold"], {"hold_time_s": 1.0})
        self.assertEqual(raw["stages"], {"dry_seconds": 30, "base_only_attempts": 10, "zero_attempts": 10})

    def test_filled_file_loads_and_digest_ignores_approval(self):
        s = load_safety(write_safety(self.folder))
        self.assertTrue(s.approved)
        self.assertIsNone(s.rule.empty)  # "off"
        self.assertEqual(s.limits.torque.shape, (14,))
        self.assertEqual(s.reset.ready_q.shape, (14,))
        self.assertEqual(s.max_steps, 60)
        other = load_safety(write_safety(self.folder, approved_by="someone else", approved_date="2026-12-20"))
        self.assertEqual(s.digest, other.digest)
        changed = load_safety(write_safety(self.folder, **{"limits.over_insertion_m": 0.003}))
        self.assertNotEqual(s.digest, changed.digest)
        lowered = load_safety(write_safety(self.folder, **{"stages.zero_attempts": 1}))
        self.assertNotEqual(s.digest, lowered.digest)

    def test_unapproved_mock_and_inconsistent_values(self):
        s = load_safety(write_safety(self.folder, approved_by=None))
        with self.assertRaises(Incomplete):
            s.require_approval()
        with self.assertRaises(Incomplete):
            load_safety(write_safety(self.folder)).require_approval()
        load_safety(write_safety(self.folder, approved_by="operator")).require_approval()
        with self.assertRaisesRegex(ValueError, "max_pause"):
            load_safety(write_safety(self.folder, **{"limits.max_pause_s": 0.8}))
        with self.assertRaises(ValueError):
            load_safety(write_safety(self.folder, **{"limits.torque_nm": {"right": [1.0] * 6, "left": [1.0] * 7}}))

    def test_learner_limits_must_match(self):
        s = load_safety(write_safety(self.folder))
        s.check_learner(LearnerConfig())
        with self.assertRaises(ValueError):
            s.check_learner(LearnerConfig(action_scale=(0.003, 0.002, 0.003)))
        with self.assertRaises(ValueError):
            s.check_learner(LearnerConfig(rotation_axes=(0,), rotation_scale=(0.01,)))

    def test_hold_time_must_be_one_second(self):
        for value in (0.9, 2.0, 600.0):
            with self.assertRaisesRegex(ValueError, "hold_time_s"):
                load_safety(write_safety(self.folder, **{"hold.hold_time_s": value}))
        with self.assertRaises(Incomplete):
            load_safety(write_safety(self.folder, **{"hold.hold_time_s": None}))

    def test_stage_thresholds_and_reset_limits(self):
        for key, value in (
            ("stages.base_only_attempts", 0),
            ("stages.zero_attempts", 2.5),
            ("stages.dry_seconds", 0),
            ("reset.max_joint_speed_rad_s", 0),
            ("reset.retreat_m", -0.01),
        ):
            with self.assertRaises(ValueError, msg=key):
                load_safety(write_safety(self.folder, **{key: value}))
        with self.assertRaises(ValueError):
            load_safety(write_safety(self.folder, **{"reset.ready_q": {"right": [0.0] * 7}}))
        with self.assertRaises(Incomplete):
            load_safety(write_safety(self.folder, **{"stages": {"dry_seconds": 30, "base_only_attempts": 10,
                                                                "zero_attempts": None}}))


if __name__ == "__main__":
    unittest.main()
