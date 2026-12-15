"""F2-03, F1-09, F2-05: approval placeholders, gate.empty off, residual axes, limit order."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rby1_resfit.safety.config import Incomplete, load_safety
from rby1_resfit.tests.test_safety_config import write_safety


class SafetyFile(unittest.TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name)

    def test_placeholder_approvals_are_refused(self):
        for who, when in (
            ("MOCK", "2026-12-15"),
            ("  ", "2026-12-15"),
            ("<APPROVER>", "2026-12-15"),
            ("TBD", "2026-12-15"),
            ("[결정 필요]", "2026-12-15"),
            (True, "2026-12-15"),
            ("operator", "TBD"),
            ("operator", "   "),
        ):
            with self.subTest(who=who, when=when), self.assertRaises(Incomplete):
                load_safety(write_safety(self.folder, approved_by=who, approved_date=when)).require_approval()
        load_safety(write_safety(self.folder, approved_by="operator", approved_date="2026-12-15")).require_approval()

    def test_bare_off_disables_the_empty_check(self):
        path = write_safety(self.folder)
        path.write_text(path.read_text().replace("empty: 'off'", "empty: off"))
        self.assertIn("empty: off", path.read_text())
        self.assertIsNone(load_safety(path).rule.empty)

    def test_rotation_axes_are_distinct_xyz_indices(self):
        for axes in ([0, 0], [3], [True]):
            with self.subTest(axes=axes), self.assertRaisesRegex(ValueError, "rotation_axes"):
                load_safety(
                    write_safety(
                        self.folder,
                        **{"residual.rotation_axes": axes, "residual.rotation_scale_rad": [0.01] * len(axes)},
                    )
                )

    def test_limit_signs_and_order_are_already_checked(self):
        for change in (
            {"limits.joint_margin_rad": -0.01},
            {"limits.max_pause_s": 0.0},
            {"limits.left_min_m": [0.3, -0.2, -0.2]},
            {"gate.close": 0.8},
            {"gate.near_m": 0.1},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                load_safety(write_safety(self.folder, **change))


if __name__ == "__main__":
    unittest.main()
