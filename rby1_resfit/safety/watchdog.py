"""Independent SDK monitor for operator stops, heartbeat and load limits (ADR-037).

A spawned process with its own read-only connection calls cancel_control when the
operator presses s, the executor stops beating, or arm torque/current exceeds the
limits, even while the executor blocks on π0.5. No enable or reset calls. An
independent physical emergency stop is still required.
"""

import multiprocessing as mp
import time

import numpy as np

from .checks import Rejected, SystemFault


def _monitor(address, limits, connect, heartbeat, tick, status, disarm, interrupt):
    parent = mp.parent_process()
    with connect(address) as robot:
        heartbeat.value = tick.value = time.monotonic()
        status.value = 1
        try:
            while not disarm.wait(0.005):
                now = time.monotonic()
                if (
                    not parent.is_alive()
                    or now - heartbeat.value >= limits.max_pause
                ):
                    status.value = -2
                    break
                if interrupt.is_set():
                    status.value = (
                        2  # operator interrupt, distinct from measured overload
                    )
                    break
                state = robot.get_state()
                tau = np.asarray(state.torque)[10:24] - np.asarray(state.gravity)[10:24]
                current = np.asarray(state.current)[10:24]
                if not np.isfinite(np.r_[tau, current]).all():
                    status.value = -2
                    break
                if np.any(np.abs(tau) > limits.torque) or np.any(
                    np.abs(current) > limits.current
                ):
                    status.value = -1
                    break
                tick.value = now
        finally:
            if not disarm.is_set() or status.value != 1:
                if status.value == 1:
                    status.value = -2
                confirmed = False
                try:
                    confirmed = robot.cancel_control()
                finally:  # a raised cancel is an unconfirmed stop too (T-01)
                    if not confirmed:
                        status.value = -3


class Watchdog:
    def __init__(self, address, limits, connect=None):
        if connect is None:
            from ..robot.reader import connect_reader as connect
        ctx = mp.get_context("spawn")
        self.limits = limits
        self.heartbeat = ctx.Value("d", 0)
        self.tick = ctx.Value("d", 0)
        self.status = ctx.Value("i", 0)
        self.disarm, self.interrupt = ctx.Event(), ctx.Event()
        self.child = ctx.Process(
            target=_monitor,
            args=(
                address,
                limits,
                connect,
                self.heartbeat,
                self.tick,
                self.status,
                self.disarm,
                self.interrupt,
            ),
            daemon=True,
        )

    def arm(self):
        self.child.start()
        deadline = time.monotonic() + 15
        while (
            self.status.value == 0
            and self.child.is_alive()
            and time.monotonic() < deadline
        ):
            time.sleep(0.005)
        self.require()

    def require(self):
        now = time.monotonic()
        if self.status.value < -1:
            raise SystemFault("Watchdog failed or its stop was not confirmed")  # never hidden by a stop key
        if self.status.value in (-1, 2) or self.interrupt.is_set():
            raise Rejected("Operator stop or joint load limit exceeded")  # the monitor exits after this stop
        if self.child.pid is not None and not self.child.is_alive():
            raise SystemFault("Watchdog exited without a confirmed stop")
        if (
            self.status.value != 1
            or not self.child.is_alive()
            or now - self.tick.value >= self.limits.max_pause
            or now - self.heartbeat.value >= self.limits.max_pause
        ):
            raise SystemFault("Watchdog unavailable or expired")

    def beat(self):
        self.require()
        self.heartbeat.value = time.monotonic()

    def close(self):
        self.disarm.set()
        if self.child.pid is not None:
            self.child.join(2)
            if self.child.is_alive():  # a leftover monitor could cancel a later attempt's control
                self.child.terminate()
                self.child.join(2)
            if self.child.is_alive():
                self.child.kill()
                self.child.join(2)
            if self.child.exitcode != 0 or self.status.value < -1:
                raise SystemFault("Watchdog connection, heartbeat or stop failed")
