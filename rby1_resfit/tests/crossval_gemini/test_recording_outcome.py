"""H-05: ESC after a decided demo (e.g. during the reset) ends the session but keeps the verdict."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rby1_resfit.data.stage_recorder import StageRecorder


class RecordingOutcome(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rec = StageRecorder(Path(tmp.name), "full", 30, "task", "left")
        self.rec.say = lambda msg: None
        self.rec.start_loop(recording=True, duration=60)

    def record(self, verdict):
        for key in ("a", verdict):
            self.rec.on_add_frame()
            self.rec.on_add_frame()
            self.rec.on_key(key)
        self.rec.end_loop()
        self.rec.start_loop(recording=False, duration=20)

    def test_escape_in_the_reset_keeps_a_decided_outcome(self):
        for verdict, outcome in (("1", "success"), ("0", "failure")):
            with self.subTest(outcome=outcome):
                self.setUp()
                self.record(verdict)
                self.rec.on_key("q")
                self.assertTrue(self.rec.events["stop_recording"])
                ep = self.rec.begin_save(0)
                self.assertEqual(ep.outcome, outcome)
                self.assertNotIn("q", [k["key"] for k in ep.keys])

    def test_escape_before_a_verdict_still_aborts(self):
        self.rec.on_add_frame()
        self.rec.on_key("q")
        ep = self.rec.begin_save(0)
        self.assertEqual(ep.outcome, "aborted")
        self.assertIn("q", [k["key"] for k in ep.keys])


if __name__ == "__main__":
    unittest.main()
