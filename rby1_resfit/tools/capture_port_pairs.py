"""Record port mouth / seated joint pairs for calibrate_port. Reads robot state only.

[UPC] Run while another terminal teleoperates the robot. This tool opens a
second SDK connection and calls only the model probe, connect, model (joint
names), get_state and disconnect. It never powers, servos, enables control,
opens a command stream, sends a command or changes the tool flange voltage.

Keys: a = mouth pose (aligned, tip at the port entrance), i = seated pose (depth
line at the entrance), u = undo the last sample, w = write pairs.npz and exit,
q = quit without writing (press twice), h = help.
"""

from __future__ import annotations

import argparse
import json
import queue
import time
from pathlib import Path

import numpy as np
import yaml

from rby1_resfit.executor.kinematics import ModelM, calibrate

CONFIG = Path(__file__).resolve().parents[1] / "configs/robot.yaml"
HELP = "[pairs] a=입구 자세  i=체결 자세  u=마지막 취소  w=저장 후 종료  q=저장 없이 종료(두 번)  h=도움말"
MIN_PAIRS = 5


class Stationary(ValueError):
    pass


class PairCapture:
    """Average a short window of measured q26 and pair mouth -> seated samples."""

    def __init__(self, read_q, *, samples=10, period=1 / 30, tolerance=1e-3, sleep=time.sleep):
        if samples < 2 or period <= 0 or tolerance <= 0:
            raise ValueError("Invalid capture window")
        self.read_q, self.samples, self.period, self.tolerance = read_q, samples, period, tolerance
        self.sleep = sleep
        self.pairs: list[tuple[np.ndarray, np.ndarray]] = []
        self.pending: np.ndarray | None = None
        self.times: list[tuple[float, float]] = []
        self._pending_time = 0.0
        self._quit = False

    def capture(self) -> np.ndarray:
        rows = []
        for i in range(self.samples):
            if i:
                self.sleep(self.period)
            q = np.asarray(self.read_q(), dtype=np.float64)
            if q.shape != (26,) or not np.isfinite(q).all():
                raise ValueError("Expected finite q26 from the robot state")
            rows.append(q)
        rows = np.stack(rows)
        spread = np.ptp(rows, axis=0).max()
        if spread > self.tolerance:
            raise Stationary(f"움직이는 중이다(관절 최대 변화 {spread:.4f} rad). 멈춘 뒤 다시 누른다")
        return rows.mean(axis=0)

    def key(self, ch: str) -> str:
        """Return a message for the operator. 'done' and 'abort' end the session."""
        if ch != "q":
            self._quit = False
        if ch == "a":
            replaced = self.pending is not None
            self.pending, self._pending_time = self.capture(), time.time()
            return "[pairs] 입구 자세 기록" + ("(이전 입구 자세를 대체)" if replaced else "") + ". 이제 체결 후 i"
        if ch == "i":
            if self.pending is None:
                return "[pairs] 입구 자세(a)를 먼저 기록한다"
            seated = self.capture()
            self.pairs.append((self.pending, seated))
            self.times.append((self._pending_time, time.time()))
            self.pending = None
            return f"[pairs] {len(self.pairs)}쌍 기록. {self.summary()}"
        if ch == "u":
            if self.pending is not None:
                self.pending = None
                return "[pairs] 입구 자세 취소"
            if self.pairs:
                self.pairs.pop()
                self.times.pop()
                return f"[pairs] 마지막 쌍 취소. 남은 쌍 {len(self.pairs)}"
            return "[pairs] 취소할 기록이 없다"
        if ch == "w":
            if len(self.pairs) < MIN_PAIRS:
                return f"[pairs] {MIN_PAIRS}쌍 이상 필요하다(현재 {len(self.pairs)})"
            return "done"
        if ch == "q":
            if self._quit:
                return "abort"
            self._quit = True
            return "[pairs] 저장하지 않고 끝내려면 q를 한 번 더 누른다"
        if ch == "h":
            return HELP
        return ""

    def summary(self) -> str:
        if not self.pairs:
            return ""
        model = _model()
        depth = [
            np.linalg.norm(model.fk(b)[:3, 3] - model.fk(a)[:3, 3]) * 1000 for a, b in self.pairs
        ]
        return "쌍별 이동 거리(mm) " + ", ".join(f"{d:.1f}" for d in depth)

    def save(self, path: Path, meta: dict) -> dict:
        if len(self.pairs) < MIN_PAIRS:
            raise ValueError(f"Need at least {MIN_PAIRS} pairs")
        approach, inserted = (np.stack(x) for x in zip(*self.pairs, strict=True))
        report = check_pairs(approach, inserted)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            np.savez(
                out,
                approach_q=approach,
                inserted_q=inserted,
                capture_time=np.asarray(self.times, dtype=np.float64),
                meta=json.dumps({**meta, "check": report}, ensure_ascii=False),
            )
        return report


_MODEL = None


def _model() -> ModelM:
    global _MODEL
    if _MODEL is None:
        _MODEL = ModelM()
    return _MODEL


def check_pairs(approach: np.ndarray, inserted: np.ndarray) -> dict:
    """Same checks as calibrate_port, plus per-pair direction and depth for review."""
    model = _model()
    before = np.stack([model.fk(q)[:3, 3] for q in approach])
    after = np.stack([model.fk(q)[:3, 3] for q in inserted])
    diff = after - before
    length = np.linalg.norm(diff, axis=1)
    mean = diff.mean(0)
    if np.linalg.norm(mean) < 1e-6 or np.any(length < 1e-6):
        angles = None  # no insertion motion in at least one pair; calibrate reports why
    else:
        cosine = diff @ (mean / np.linalg.norm(mean)) / length
        angles = np.degrees(np.arccos(np.clip(cosine, -1, 1))).round(2).tolist()
    report = {
        "pairs": len(approach),
        "depth_mm": (length * 1000).round(2).tolist(),
        "direction_error_deg": angles,
        "mouth_std_mm": (before.std(0) * 1000).round(2).tolist(),
        "seated_std_mm": (after.std(0) * 1000).round(2).tolist(),
    }
    try:
        port = calibrate(model, approach, inserted)
        report.update(ok=True, depth_m=float(port.depth), port_z=port.axes[:, 2].round(4).tolist())
    except ValueError as exc:
        report.update(ok=False, error=str(exc))
    return report


def connect_read_only(address: str):
    """Second client connection. Read-only calls only."""
    import rby1_sdk as rby
    from lerobot_robot_rby1.model_probe import detect_model_and_version

    model, version = detect_model_and_version(address, 3.0)
    if (model, version) != ("m", "1.2"):
        raise SystemExit(f"[pairs] Model M 1.2 필요. 감지된 모델 {model}, 버전 {version}")
    robot = rby.create_robot_m(address)
    if not robot.connect():
        raise SystemExit(f"[pairs] {address} 연결 실패")
    if list(robot.model().robot_joint_names) != list(_model().model.robot_joint_names):
        robot.disconnect()
        raise SystemExit("[pairs] SDK 관절 순서가 프로젝트 모델과 다르다")
    return robot


def fresh_reader(robot, *, retries: int = 10, sleep=time.sleep):
    """q26 from a state whose SDK time advanced. A repeated time is read again (N7), never a crash
    that would lose the pairs already taken."""
    last = -np.inf

    def read() -> np.ndarray:
        nonlocal last
        for _ in range(retries):
            state = robot.get_state()
            ts = state.timestamp
            ts = float(ts.timestamp() if hasattr(ts, "timestamp") else ts)
            if np.isfinite(ts) and ts > last:
                last = ts
                return np.asarray(state.position, dtype=np.float64)
            sleep(1 / 300)
        raise ValueError("로봇 상태 시각이 갱신되지 않는다. 다시 누른다")

    return read


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--output", type=Path, required=True, help="new pairs NPZ, e.g. calib/pairs_20261215.npz")
    p.add_argument("--config", type=Path, default=CONFIG)
    p.add_argument("--samples", type=int, default=10, help="samples averaged per pose at 30 Hz")
    p.add_argument("--tolerance", type=float, default=1e-3,
                   help="max joint change (rad) within one capture; larger means the arm is still moving")
    args = p.parse_args(argv)
    if args.output.suffix != ".npz" or args.output.exists():
        raise SystemExit("[pairs] 새 .npz 경로가 필요하다")
    from rby1_resfit.data.key_listener import StdinKeyListener

    if not StdinKeyListener.available():
        raise SystemExit("[pairs] 키 입력용 터미널(tty)에서 실행해야 한다")
    address = yaml.safe_load(args.config.read_text())["robot"]["address"]
    robot = connect_read_only(address)
    capture = PairCapture(fresh_reader(robot), samples=args.samples, tolerance=args.tolerance)
    keys: queue.Queue[str] = queue.Queue()
    listener = StdinKeyListener(keys.put)
    print(HELP, flush=True)
    listener.start()
    result = None
    try:
        while result is None:
            try:
                ch = keys.get(timeout=0.2)
            except queue.Empty:
                if not listener._thread.is_alive():
                    result = "abort"  # terminal closed
                continue
            try:
                message = capture.key(ch)
            except ValueError as exc:  # Stationary, or no fresh state: keep the pairs taken so far
                message = str(exc)
            if message in ("done", "abort"):
                result = message
            elif message:
                print(message, flush=True)
    finally:
        listener.stop()
        robot.disconnect()
    if result != "done":
        print("[pairs] 저장하지 않고 종료")
        return
    meta = {"address": address, "robot": "m", "version": "1.2", "samples": args.samples, "tolerance": args.tolerance}
    report = capture.save(args.output, meta)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["ok"]:
        print("[pairs] 보정 검사 실패. 원본은 저장했다. 다시 기록한다")
    else:
        print(f"[pairs] 저장 {args.output}. 다음: python -m rby1_resfit.tools.calibrate_port {args.output} <port.npz>")


if __name__ == "__main__":
    main()
