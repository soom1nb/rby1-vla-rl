"""Single-key reader on the launching terminal (works over ssh, no X display needed)."""

from __future__ import annotations

import atexit
import logging
import os
import select
import sys
import termios
import threading
import tty
from collections.abc import Callable


def escape(pending: str, ch: str) -> tuple[str, str | None]:
    """Drop arrow and function-key sequences so their digits never reach the operator keys."""
    if pending == "\x1b" and ch in "[O":
        return pending + ch, None
    if pending == "\x1bO":
        return "", None
    if pending.startswith("\x1b["):
        if "\x20" <= ch <= "\x3f":
            return pending + ch, None
        if "\x40" <= ch <= "\x7e":
            return "", None
    if ch == "\x1b":
        return ch, None
    return "", ch


class StdinKeyListener:
    def __init__(self, on_key: Callable[[str], None]) -> None:
        self._on_key = on_key
        self._stop = threading.Event()
        self._fd = sys.stdin.fileno()
        self._old = None
        self._thread = threading.Thread(target=self._run, name="resfit-keys", daemon=True)

    @staticmethod
    def available() -> bool:
        return sys.stdin.isatty()

    def start(self) -> None:
        self._old = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd)
        atexit.register(self.restore)
        self._thread.start()

    def _run(self) -> None:
        pending = ""
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select([self._fd], [], [], 0.1)
                if not ready:
                    pending = ""
                    continue
                data = os.read(self._fd, 32)
            except OSError:
                data = b""
            if not data:  # dropped SSH session
                self._on_key("q")
                return
            for ch in data.decode(errors="ignore"):
                pending, key = escape(pending, ch)
                if key is None:
                    continue
                try:
                    self._on_key(key)
                except Exception:
                    logging.getLogger(__name__).exception("[stage] 키 처리 오류")
                    self._on_key("q")
                    return

    def restore(self) -> None:
        if self._old is not None:
            try:
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)
            except termios.error:
                pass  # terminal disconnected
            self._old = None
            atexit.unregister(self.restore)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)
        self.restore()
