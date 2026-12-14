"""Operator keys for the RL executor (docs/09 §1).

Q10 (ADR-027): no deadman device. The assistant holds the hardware EMO and the
software stop is `s`, which ends the running attempt as F8. A closed key
terminal ends it as invalid (x), like `q`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

HELP = (
    "[run] 키: t=리셋(후퇴→ready→텔레옵)  r=시작  1=성공  0+2~8=실패 F2~F8  x=무효  "
    "s=즉시 정지(F8)  q=세션 종료(진행 중 시도는 x)  h=도움말"
)
CODES = {str(i): f"F{i}" for i in range(2, 9)}


class Operator:
    def __init__(self, say: Callable[[str], None] = print, alive: Callable[[], bool] = lambda: True):
        self._lock = threading.Lock()
        self._say, self._alive = say, alive
        self._zero = False
        self._verdict = ""
        self._stop = self._quit = self._start = self._reset = False

    @property
    def alive(self) -> bool:
        return bool(self._alive())

    def on_key(self, ch: str) -> None:
        message = ""
        with self._lock:
            if self._zero:
                self._zero = False
                if ch in CODES:
                    self._verdict = CODES[ch]
                    message = f"[run] 실패 {self._verdict}"
                else:
                    message = "[run] 실패 입력 취소. 0 다음에 2~8을 누른다"
            elif ch == "0":
                self._zero = True
                message = "[run] 실패 코드: 2=낙하 3=입구 걸림 4=정렬 이탈 5=부분 체결 6=미삽입 7=시간 초과 8=안전 정지"
            elif ch == "1":
                self._verdict, message = "success", "[run] 성공"
            elif ch == "x":
                self._verdict, message = "x", "[run] 무효(x)"
            elif ch == "s":
                self._stop, message = True, "[run] 정지(s)"
            elif ch == "q":
                self._quit, message = True, "[run] 세션 종료 요청(q)"
            elif ch == "r":
                self._start = True
            elif ch == "t":
                self._reset = True
            elif ch == "h":
                message = HELP
        if message:
            self._say(message)

    @property
    def stopped(self) -> bool:
        return self._stop

    @property
    def quit(self) -> bool:
        return self._quit or not self.alive

    def take(self, flag: str) -> bool:
        """Consume a one-shot request: 'start' (r) or 'reset' (t)."""
        name = {"start": "_start", "reset": "_reset"}[flag]
        with self._lock:
            value = getattr(self, name)
            setattr(self, name, False)
            return value

    def outcome(self) -> str:
        """Feedback for the running step: '', 'success', 'F2'..'F8' or 'x' (also on q).

        `s` overrides a success key: a stopped attempt is F8.
        """
        with self._lock:
            if self._quit or not self.alive:
                return "x"
            if self._stop:
                return "F8"
            return self._verdict

    def take_verdict(self) -> str:
        with self._lock:
            verdict, self._verdict = self._verdict, ""
            return verdict

    def begin(self) -> None:
        """Clear everything from the reset before an attempt starts."""
        with self._lock:
            self._verdict, self._zero, self._stop, self._start, self._reset = "", False, False, False, False
