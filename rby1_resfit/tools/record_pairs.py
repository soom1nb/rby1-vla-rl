"""Collect paired Model M 1.2 poses through a read-only SDK connection."""

import argparse
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import yaml

from ..executor.kinematics import finite
from ..safety.config import CONFIGS


@contextmanager
def connect_reader(address):
    import rby1_sdk as sdk
    from lerobot_robot_rby1.model_probe import detect_model_and_version

    if detect_model_and_version(address, 3.0) != ("m", "1.2"):
        raise RuntimeError("Require Model M 1.2")
    robot = sdk.create_robot(address, "m")
    try:
        if not robot.connect(max_retries=1, timeout_ms=1000):
            raise ConnectionError("Robot unavailable")
        yield robot
    finally:
        robot.disconnect()


def sample(robot, previous):
    state = robot.get_state()
    ts = state.timestamp
    ts = float(ts.timestamp() if hasattr(ts, "timestamp") else ts)
    if not np.isfinite(ts) or ts <= previous:
        raise ValueError("Stale or invalid SDK state time")
    return finite(state.position, (26,)).copy(), ts


def capture(robot, output, count, prompt=input):
    if count < 5 or output.suffix != ".npz" or output.exists() or output.is_symlink():
        raise ValueError("Need >=5 pairs and a new .npz output")
    from .capture_port_pairs import PairCapture, check_pairs

    rows, previous = [], -np.inf

    def read():
        nonlocal previous
        q, previous = sample(robot, previous)
        return q

    while len(rows) < count:
        pair = []
        for name in ("approach", "inserted"):
            key = prompt(
                f"Pair {len(rows) + 1}/{count} {name}: Enter=capture, r=redo pair, q=abort > "
            ).strip()
            if key == "q":
                return False
            if key:
                break
            q = PairCapture(read).capture()
            pair.append((q, previous))
        if len(pair) == 2:
            rows.append(pair)
    report = check_pairs(
        np.stack([a[0] for a, b in rows]), np.stack([b[0] for a, b in rows])
    )
    if not report["ok"]:
        raise ValueError(report)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent) as tmp:
        np.savez(
            tmp,
            approach_q=np.stack([a[0] for a, b in rows]),
            inserted_q=np.stack([b[0] for a, b in rows]),
            state_times=np.array([[a[1], b[1]] for a, b in rows]),
            saved_at=time.time(),
        )
        tmp.flush()
        output.hardlink_to(tmp.name)
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--robot", type=Path, default=CONFIGS / "robot.local.yaml")
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--count", type=int, default=5)
    p.add_argument("--read-device", action="store_true", required=True)
    args = p.parse_args()
    address = yaml.safe_load(args.robot.read_text())["robot"]["address"]
    with connect_reader(address) as robot:
        if capture(robot, args.output, args.count):
            print(f"Saved {args.count} pairs to {args.output}")


if __name__ == "__main__":
    main()
