"""Checkpoint retention: the latest few, one every N episodes, and the best evaluated one."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

NAME = re.compile(r"ep(\d{6})\.pt")


def episode_number(path: Path) -> int | None:
    match = NAME.fullmatch(path.name)
    return int(match.group(1)) if match else None


def wilson_lower(success: int, valid: int, z: float = 1.96) -> float:
    rate = success / valid
    margin = z * math.sqrt(rate * (1 - rate) / valid + z * z / (4 * valid * valid))
    return (rate + z * z / (2 * valid) - margin) / (1 + z * z / valid)


def best_evaluated(scores: Path, *, run_id=None) -> int | None:
    """Highest Wilson lower bound (95%) in eval_scores.json; ties go to the later snapshot."""
    if not scores.is_file():
        return None
    best = None
    for name, row in json.loads(scores.read_text()).items():
        if run_id is not None and row.get("run_id") != run_id:
            continue
        number = episode_number(Path(name))
        valid = int(row.get("valid", 0))
        if number is None or valid < 1 or not 0 <= int(row["success"]) <= valid:
            continue
        key = (wilson_lower(int(row["success"]), valid), number)
        if best is None or key > best[0]:
            best = (key, number)
    return None if best is None else best[1]


def keep(
    numbers, *, latest: int = 3, every: int = 25, best: int | None = None, protect=()
) -> set[int]:
    numbers = sorted(set(numbers))
    kept = (
        set(numbers[-latest:]) | {n for n in numbers if n % every == 0} | set(protect)
    )
    if best is not None:
        kept.add(best)
    return kept & set(numbers)


def prune(folder: Path, **policy) -> list[Path]:
    """Delete epNNNNNN.pt files outside the retention set. Other files are never touched."""
    files = {
        n: p for p in folder.glob("ep*.pt") if (n := episode_number(p)) is not None
    }
    kept = keep(files, **policy)
    removed = []
    for number, path in sorted(files.items()):
        if number not in kept:
            path.unlink()
            removed.append(path)
    return removed
