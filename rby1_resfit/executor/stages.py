"""Record physical bring-up stages. Repeating a stage revokes every later pass."""

import fcntl
import hashlib
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import yaml

from ..rl.train import digest
from ..safety.checks import Rejected

STAGES = ("dry", "base_only", "zero")


def healthy(stage, rows, count):
    if count < 1:
        return False
    if stage == "dry":
        return (
            len(rows) == 1
            and rows[0].get("dry") is True
            and rows[0]["samples"] == count
        )
    if len(rows) != count:
        return False
    for row in rows:
        if (
            row["result"] not in (0, 1)
            or row.get("steps", 0) <= 0
            or row.get("safety_stop")
            or row.get("failure") == "F8"
        ):
            return False
        if stage == "zero" and not (0 <= row.get("max_residual_q", np.inf) < 1e-6):
            return False
    return True


class StageLog:
    def __init__(self, path):
        self.path = Path(path)

    def passes(self, key):
        passed = []
        if self.path.is_file():
            with self.path.open() as file:
                for line in file:
                    row = json.loads(line)
                    if row["key"] != key:
                        continue
                    n = STAGES.index(row["stage"])
                    del passed[n:]
                    if row["passed"] is True and len(passed) == n:
                        passed.append(row["stage"])
        return passed

    def record(self, stage, key, passed, **details):
        entry = dict(stage=stage, key=key, passed=passed, time=time.time(), **details)
        with self.path.open("a") as log:
            log.write(json.dumps(entry, allow_nan=False) + "\n")
            log.flush()
            os.fsync(log.fileno())

    @contextmanager
    def session(self, stage, key, count):
        if count < 1:
            raise ValueError("Need positive attempt count")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(self.path.suffix + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            validated = self.passes(key)
            required = STAGES.index(stage) if stage in STAGES else len(STAGES)
            if stage == "full_base":
                required = 1
            if len(validated) < required:
                raise Rejected(
                    f"Complete {STAGES[len(validated)]} with this setup first"
                )
            rows = []
            if stage in STAGES:
                # An exception or interrupted process must invalidate a past success.
                self.record(stage, key, False, status="started", requested=count)
            yield rows
            if stage in STAGES:
                passed = healthy(stage, rows, count)
                self.record(
                    stage,
                    key,
                    passed,
                    status="completed",
                    recorded=len(rows),
                    requested=count,
                )
                if not passed:
                    raise Rejected(
                        f"{stage} incomplete or stopped. See recorded attempts."
                    )


def stage_session(args):
    limits = yaml.safe_load(args.safety.read_text())
    limits.pop(
        "allow_real", None
    )  # Opt-in can change after observation-only diagnostics.
    site_hash = hashlib.sha256(
        json.dumps(limits, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    key = {
        "robot": digest(args.robot),
        "site": site_hash,
        "port": digest(args.calibration),
        "pi05": args.checkpoint_id,
        "endpoint": [args.host, args.port],
        "mock": False,
    }
    stage = "dry" if args.dry else args.mode
    if args.full_task and stage == "base_only":
        stage = "full_base"
    return StageLog(args.stage_log or args.run / "stage_log.jsonl").session(
        stage, key, args.max_steps if args.dry else args.attempts
    )
