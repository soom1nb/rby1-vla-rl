"""Operator keys for the RL executor (docs/09 §1).

Q10 (ADR-034): no deadman device. The assistant holds the hardware EMO and the
software stop is `s`, which ends the running attempt as F8 and no later key
changes that. `on_stop` runs at once (the watchdog's cancel_control). A closed
key terminal ends an attempt as invalid (x), like `q`. Full-task runs add
0+0 (F0, pickup) and 0+1 (F1, handover).
"""

from __future__ import annotations

import threading
from collections.abc import Callable

HELP = (
    "[run] 키: t=리셋(후퇴→ready→텔레옵)  r=시작  1=성공  0+2~8=실패 F2~F8  x=무효  "
    "s=즉시 정지(F8)  q=세션 종료(진행 중 시도는 x)  h=도움말  전체 작업: 0+0=집기 실패 F0, 0+1=전달 실패 F1"
)
CODES = {str(i): f"F{i}" for i in range(2, 9)}


class Operator:
    def __init__(
        self,
        say: Callable[[str], None] = print,
        alive: Callable[[], bool] = lambda: True,
        *,
        full_task: bool = False,
    ):
        self._lock = threading.Lock()
        self._say, self._alive = say, alive
        self.full_task = full_task
        self.on_stop: Callable[[], None] | None = None
        self._zero = False
        self._verdict = ""
        self._stop = self._quit = False
        self._window = None  # only idle and teleop may request a new action
        self._request = None

    @property
    def alive(self) -> bool:
        return bool(self._alive())

    def on_key(self, ch: str) -> None:
        message = ""
        with self._lock:
            if ch == "s":
                self._zero = False
                self._request = None
                self._stop, message = True, "[run] 정지(s)"
            elif ch == "q":
                self._zero = False
                self._request = None
                self._quit, message = True, "[run] 세션 종료 요청(q)"
            elif self._zero:
                self._zero = False
                if ch in CODES or (self.full_task and ch in "01"):
                    self._verdict = CODES.get(ch, f"F{ch}")
                    message = f"[run] 실패 {self._verdict}"
                else:
                    message = "[run] 실패 입력 취소. 0 다음에 2~8을 누른다"
            elif ch == "0":
                self._zero = True
                message = "[run] 실패 코드: 2=낙하 3=입구 걸림 4=정렬 이탈 5=부분 체결 6=미삽입 7=시간 초과 8=안전 정지" + (
                    " 0=집기 1=전달" if self.full_task else ""
                )
            elif ch == "1":
                self._verdict, message = "success", "[run] 성공"
            elif ch == "x":
                self._verdict, message = "x", "[run] 무효(x)"
            elif ch in ("r", "t"):
                if self._window == "idle" or (ch == "r" and self._window == "teleop" and not self._stop):
                    self._request = "start" if ch == "r" else "reset"
            elif ch == "h":
                message = HELP
        if ch == "s" and self.on_stop is not None:
            self.on_stop()
        if message:
            self._say(message)

    @property
    def stopped(self) -> bool:
        return self._stop

    @property
    def quit(self) -> bool:
        return self._quit or not self.alive

    def wait_for_request(self, *, teleop: bool = False) -> None:
        """Discard stale requests before displaying a new start/reset prompt."""
        with self._lock:
            self._window = "teleop" if teleop else "idle"
            self._request = None
            self._zero = False

    def take(self, flag: str) -> bool:
        with self._lock:
            if self._quit or not self.alive or self._request != flag:
                return False
            # A stop erased every earlier request. Only a fresh idle r/t can re-arm.
            if self._window == "idle":
                self._stop = False
            self._request = self._window = None
            return True

    def acknowledge_dry_stop(self) -> None:
        """Only the non-sending dry test consumes a stop without a fresh start."""
        with self._lock:
            self._stop = False

    def outcome(self) -> str:
        """Feedback for the running step: '', 'success', 'F0'..'F8' or 'x' (also on q).

        `s` overrides every other key, q included: a stopped attempt is F8.
        """
        with self._lock:
            if self._stop:
                return "F8"
            if self._quit or not self.alive:
                return "x"
            return self._verdict

    def take_verdict(self) -> str:
        with self._lock:
            verdict, self._verdict = self._verdict, ""
            return verdict

    def begin(self) -> None:
        """Reset verdict keys only. A stop between the start key and this call stays latched."""
        with self._lock:
            self._request = self._window = None
            self._verdict, self._zero = "", False
