"""One LeRobot terminal listener for recording controls and stage annotations."""

import logging
import os
import select
import termios

from lerobot.utils.keyboard_input import TerminalKeyListener


class RecordingKeys(TerminalKeyListener):
    """Use LeRobot's CSI/SS3/Esc parser with SSH disconnect handling."""

    def __init__(self, recorder):
        self.recorder = recorder
        super().__init__(self.dispatch)

    def dispatch(self, name):
        try:
            self.recorder.on_key(name)
        except Exception:
            self.abort()
            logging.getLogger(__name__).exception("Recording keyboard handler failed")

    def abort(self):
        # A disconnected terminal can also make printing from LeRobot fail.
        self._running = False
        self.recorder.events.update(stop_recording=True, exit_early=True)

    def _read_char(self, timeout):
        # LeRobot treats EOF as a timeout. Abort recording on a dropped terminal.
        try:
            ready, _, _ = select.select([self._fd], [], [], timeout)
            if not ready:
                return None
            data = os.read(self._fd, 1)
        except OSError:
            data = b""
        if not data:
            self.abort()
            return None
        return data.decode("ascii", errors="ignore") or None

    def stop(self):
        try:
            super().stop()
        except termios.error:
            if not self.recorder.events["stop_recording"]:
                raise
