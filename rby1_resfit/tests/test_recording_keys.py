"""Recording controls through a real pseudo-terminal without any robot."""

import os
import pty
import queue
import termios
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rby1_resfit.data.recording_keys import RecordingKeys
from rby1_resfit.data.stage_recorder import StageRecorder


class RecordingKeysTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rec = StageRecorder(Path(tmp.name), "full", 30, "task", "left")
        self.rec.say = lambda msg: None
        self.rec.start_loop(recording=True, duration=60)
        self.rec.on_add_frame()
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.tty = os.fdopen(slave, "rb")
        self.addCleanup(self.tty.close)
        self.original = termios.tcgetattr(slave)
        self.seen = queue.Queue()
        handle = self.rec.on_key

        def on_key(key):
            handle(key)
            self.seen.put(key)

        self.rec.on_key = on_key
        self.listener = RecordingKeys(self.rec)
        with patch("sys.stdin", self.tty):
            self.listener.start()
        self.addCleanup(self.listener.stop)

    def send(self, raw, expected):
        os.write(self.master, raw.encode())
        for key in expected:
            self.assertEqual(self.seen.get(timeout=2), key)

    def test_arrows_and_reset(self):
        self.send("\x1b[C", ["right"])
        self.assertTrue(self.rec.events["exit_early"])
        self.rec.events["exit_early"] = False
        self.rec.end_loop()
        self.rec.start_loop(recording=False, duration=20)
        self.send("\x1bOC", ["right"])
        self.assertTrue(self.rec.events["exit_early"])
        self.assertEqual(self.rec.begin_save(0).outcome, "unreviewed")
        self.listener.stop()
        self.assertEqual(termios.tcgetattr(self.tty), self.original)

    def test_left_discards_marks_with_buffer(self):
        for left in ("\x1b[D", "\x1bOD"):
            self.rec.events.update(exit_early=False, rerecord_episode=False)
            self.rec.on_add_frame()
            self.send("a" + left, ["a", "left"])
            self.assertTrue(self.rec.events["rerecord_episode"])
            self.assertTrue(self.rec.events["exit_early"])
            self.rec.on_clear()
            self.assertIsNone(self.rec._cur.align_frame)
            self.assertFalse(self.rec._cur.keys)

    def test_bare_escape_and_split_arrow_are_ignored_and_q_aborts(self):
        self.send("\x1b", ["esc"])
        time.sleep(0.05)
        self.send("[C", ["[", "C"])  # the rest of an arrow that arrived split over SSH
        self.assertFalse(any(self.rec.events.values()))
        self.send("q", ["q"])
        self.assertTrue(self.rec.events["stop_recording"])
        self.assertTrue(self.rec.events["exit_early"])
        episode = self.rec.begin_save(0)
        self.assertEqual(episode.outcome, "aborted")
        self.assertEqual(episode.keys[-1]["key"], "q")

    def test_removed_keys_have_no_effect(self):
        self.send("a", "a")
        self.rec.on_add_frame()
        with patch.object(self.rec, "say") as say:
            self.send("ufmhe", "ufmhe")
            say.assert_not_called()
        self.assertFalse(any(self.rec.events.values()))
        self.send("1", "1")
        episode = self.rec.begin_save(0)
        self.assertTrue(episode.success)
        self.assertEqual(episode.align_frame, 0)
        self.assertEqual([event["key"] for event in episode.keys], ["a", "1"])

    def test_repeat_alignment_replaces_boundary(self):
        self.send("a", "a")
        self.rec.on_add_frame()
        self.send("a", "a")
        self.rec.on_add_frame()
        self.send("1", "1")
        self.assertTrue(self.rec.events["exit_early"])
        self.assertEqual(self.rec.begin_save(0).align_frame, 1)

    def test_failure_ends_recording(self):
        self.send("0", "0")
        self.assertTrue(self.rec.events["exit_early"])
        self.assertEqual(self.rec.begin_save(0).outcome, "failure")

    def test_aliases(self):
        for key in "nNrRqQ":
            self.rec.events.update(
                exit_early=False, rerecord_episode=False, stop_recording=False
            )
            self.send(key, key)
            self.assertTrue(self.rec.events["exit_early"])
            self.assertEqual(self.rec.events["rerecord_episode"], key.lower() == "r")
            self.assertEqual(self.rec.events["stop_recording"], key.lower() == "q")

    def test_input_loss_interrupts_session(self):
        self.listener.stop()
        with (
            patch("select.select", return_value=([1], [], [])),
            patch("os.read", return_value=b""),
        ):
            self.listener._read_char(0.01)
        self.assertTrue(self.rec.events["stop_recording"])
        self.assertEqual(self.rec.begin_save(0).outcome, "aborted")
