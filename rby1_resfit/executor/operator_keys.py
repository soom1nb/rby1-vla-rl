"""One operator decision per attempt. Do not carry a queued r across a reset."""

import threading

from ..data.key_listener import StdinKeyListener
from ..safety.checks import Rejected


class Operator:
    def __init__(self, *, full_task=False):
        self.codes = "012345678" if full_task else "2345678"
        self.changed = threading.Condition()
        self.phase = "idle"
        self.abort = False
        self.decision = ""
        self.interrupt = None

    def key(self, key):
        with self.changed:
            if key in ("q", "s", "x"):
                self.abort |= key in ("q", "s")
                if self.decision != "F8":
                    self.decision = "F8" if key == "s" else "x"
                self.phase = "done"
                if self.interrupt is not None:
                    self.interrupt.set()
            elif self.phase == "reset" and key == "r":
                self.phase = "running"
            elif self.phase == "running" and key in ("1", "0"):
                self.decision = "success" if key == "1" else "failure"
                self.phase = "done" if key == "1" else "code"
            elif self.phase == "code" and len(key) == 1 and key in self.codes:
                self.decision = "F" + key
                self.phase = "done"
            self.changed.notify_all()

    def start(self, interrupt):
        with self.changed:
            if self.abort:
                return False
            self.decision, self.phase, self.interrupt = "", "reset", interrupt
            print(
                f"Manual reset, then r to start. 1 success, 0 + {self.codes[0]}..8 failure, x invalid, s stop, q quit",
                flush=True,
            )
            self.changed.wait_for(lambda: self.phase != "reset")
            return self.phase == "running"

    def finish(self, *, stopped=False):
        # Only wait for the failure type once the environment is stopped.
        with self.changed:
            if stopped:
                self.decision, self.phase = "F8", "done"
            if self.phase == "code":
                print(
                    f"Stopped. Failure code {self.codes[0]}..8 or x to discard",
                    flush=True,
                )
                self.changed.wait_for(lambda: self.phase != "code")
            self.phase, self.interrupt = "idle", None
            return self.decision

    def __enter__(self):
        if not StdinKeyListener.available():
            raise Rejected("Interactive terminal required")
        self.listener = StdinKeyListener(self.key)
        self.listener.start()
        return self

    def __exit__(self, *exc):
        self.listener.stop()
