"""R-01: a confirmed stop is F8 even after the monitor exits. R-06: a monitor that ignores terminate is killed."""

import unittest
from types import SimpleNamespace

from rby1_resfit.safety.checks import Rejected, SystemFault
from rby1_resfit.safety.watchdog import Watchdog


class _Child:
    def __init__(self, alive, *, stubborn=False):
        self.pid, self.alive, self.stubborn, self.exitcode, self.killed = 123, alive, stubborn, 0, False

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        pass

    def terminate(self):
        if not self.stubborn:
            self.alive = False

    def kill(self):
        self.alive, self.killed, self.exitcode = False, True, -9


class WatchdogOrder(unittest.TestCase):
    def dog(self, status, *, alive):
        dog = Watchdog("unused", SimpleNamespace(max_pause=1.0), connect=lambda *_: None)
        dog.child = _Child(alive)
        dog.status.value = status
        return dog

    def test_confirmed_stop_after_monitor_exit_is_rejected_not_fault(self):
        for status in (-1, 2):
            with self.subTest(status=status), self.assertRaises(Rejected) as caught:
                self.dog(status, alive=False).require()
            self.assertNotIsInstance(caught.exception, SystemFault)

    def test_failed_stop_or_silent_exit_is_a_fault(self):
        for status in (-2, -3, 1):
            with self.subTest(status=status), self.assertRaises(SystemFault):
                self.dog(status, alive=False).require()

    def test_interrupt_is_rejected_even_with_a_dead_child(self):
        dog = self.dog(1, alive=False)
        dog.interrupt.set()
        with self.assertRaises(Rejected) as caught:
            dog.require()
        self.assertNotIsInstance(caught.exception, SystemFault)

    def test_close_kills_a_monitor_that_ignores_terminate(self):
        dog = self.dog(1, alive=True)
        dog.child = _Child(True, stubborn=True)
        with self.assertRaises(SystemFault):  # killed: exit code is not 0
            dog.close()
        self.assertTrue(dog.child.killed)
        self.assertFalse(dog.child.is_alive())


if __name__ == "__main__":
    unittest.main()
