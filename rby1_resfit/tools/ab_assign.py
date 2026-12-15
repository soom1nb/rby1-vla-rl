"""Create blinded insertion trials and separately score full-task recordings."""

import argparse
import csv
import json
import math
import os
import random
import secrets
from collections import Counter, defaultdict
from pathlib import Path

POLICIES = ("base", "residual")
STAGES = ("pickup", "head_grasp", "handover", "approach", "align", "insert")
ASSIGNMENT = ("trial", "pair", "start_id", "reset_seed", "order", "label")
OBSERVATIONS = ("result", "failure_code", "steps", "safety_events", "front_video", "left_video", "note")
SCORES = ASSIGNMENT + OBSERVATIONS
FULL = ("trial", "policy", "executor", *STAGES, "residual_on_step", *OBSERVATIONS)


def _sheet(path, columns, records):
    with path.open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, columns)
        writer.writeheader()
        writer.writerows(records)


def plan(folder: Path, pairs: int, seed: int, full_trials=10, starts=None, training_seeds=()):
    """Randomize scenes reproducibly. Keep assignment independent of the known scene seed."""
    if pairs < 1 or full_trials < 1:
        raise ValueError("Expected positive trial counts")
    rng = random.Random(seed)
    excluded = set(training_seeds)
    if seed in excluded:
        raise ValueError("The evaluation seed was already used for training")
    if starts is None:
        # Reset seeds refer to the held-out reset sampler. No robot is moved.
        starts = {}
        while len(starts) < pairs:
            value = rng.randrange(2**31)
            if value not in excluded:
                starts[f"s{value:010d}"] = value
    if (
        not isinstance(starts, dict)
        or len(starts) < pairs
        or any(
            not isinstance(k, str) or not k.strip() or type(v) is not int or v < 0 for k, v in starts.items()
        )
        or len(set(starts.values())) != len(starts)
    ):
        raise ValueError("Expected distinct nonnegative reset seeds keyed by held-out scene ID")
    candidates = [(k, v) for k, v in starts.items() if v not in excluded]
    if len(candidates) < pairs:
        raise ValueError("Insufficient starts after excluding training seeds")
    blind = secrets.SystemRandom()
    key, sheet = [], []
    for i, (scene, reset_seed) in enumerate(rng.sample(candidates, pairs), 1):
        assignment = dict(zip("AB", blind.sample(POLICIES, 2), strict=True))
        for order, label in enumerate(blind.sample("AB", 2), 1):
            row = {
                "trial": len(sheet) + 1,
                "pair": i,
                "start_id": scene,
                "reset_seed": reset_seed,
                "order": order,
                "label": label,
            }
            sheet.append(row)
            key.append(dict(row, policy=assignment[label]))
    folder.mkdir(parents=True, exist_ok=False)
    fd = os.open(folder / "ab_key.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump({"seed": seed, "trials": key}, file, indent=2, ensure_ascii=False)
    _sheet(folder / "scores.csv", SCORES, sheet)
    _sheet(folder / "full.csv", FULL, ({"trial": i + 1} for i in range(full_trials)))


def _rows(path: Path, columns):
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != list(columns):
            raise ValueError(f"Expected columns {columns} in {path}")
        records = list(reader)
    if not records:
        raise ValueError("The trial sheet is empty")
    for index, row in enumerate(records, 1):
        if None in row or None in row.values() or row["trial"] != str(index):
            raise ValueError(f"Missing, duplicated or reordered trial {index}")
    return records


def _validate(row, *, full=False):
    trial = row["trial"]
    outcome = row["result"]
    code = row["failure_code"]
    if outcome not in ("0", "1", "x"):
        raise ValueError(f"Trial {trial} requires a definite result 0, 1 or x")
    if outcome == "x":
        if code or not row["note"].strip():
            raise ValueError(f"Invalid trial {trial} needs a reason in note and no failure code")
        return
    codes = {f"F{i}" for i in range(0 if full else 2, 9)}
    if (outcome == "0" and code not in codes) or (outcome == "1" and code):
        raise ValueError(f"Failure code inconsistent with trial {trial}")
    if not row["steps"].isdecimal() or int(row["steps"]) < 1:
        raise ValueError(f"Expected a positive step count at trial {trial}")
    if not all(row[k].strip() for k in ("front_video", "left_video")):
        raise ValueError(f"Trial {trial} needs front and left wrist video IDs")
    if full:
        values = [row[k] for k in STAGES]
        if (
            any(x not in ("0", "1") for x in values)
            or values != sorted(values, reverse=True)
            or values[-1] != outcome
        ):
            raise ValueError(f"Inconsistent full-task stages at trial {trial}")
        step = row["residual_on_step"]
        if step and (row["policy"] != "residual" or not step.isdecimal() or int(step) >= int(row["steps"])):
            raise ValueError(f"Invalid zero-based residual start at trial {trial}")
        if not step and row["policy"] == "residual" and row["align"] == "1":
            raise ValueError(f"Missing residual start at trial {trial}")


def _rate(count, n):
    """Wilson score interval with no continuity correction."""
    if n == 0:
        return {"n": 0, "successes": 0, "rate": None, "wilson95": None}
    p = count / n
    z = 1.959963984540054
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    radius = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return {
        "n": n,
        "successes": count,
        "rate": p,
        "wilson95": [max(0.0, center - radius), min(1.0, center + radius)],
    }


def _summary(rows):
    valid = [r for r in rows if r["result"] != "x"]
    times = sorted(int(r["steps"]) for r in valid if r["result"] == "1")
    failures = Counter(r["failure_code"] for r in valid if r["result"] == "0")
    # Report safety events even for invalid trials. Their denominator is all attempts.
    safety = Counter(e.strip() for r in rows for e in r["safety_events"].split("|") if e.strip())

    def quantile(fraction):
        pos = (len(times) - 1) * fraction
        lo = math.floor(pos)
        return times[lo] + (times[math.ceil(pos)] - times[lo]) * (pos - lo)

    return {
        **_rate(len(times), len(valid)),
        "attempts": len(rows),
        "invalid": len(rows) - len(valid),
        "failures": dict(failures),
        "failure_share": {k: v / failures.total() for k, v in failures.items()},
        "safety_events": dict(safety),
        "events_per_attempt": {k: v / len(rows) for k, v in safety.items()},
        "success_steps": {
            "median": quantile(0.5),
            "q1": quantile(0.25),
            "q3": quantile(0.75),
            "iqr": quantile(0.75) - quantile(0.25),
        }
        if times
        else None,
    }


def score(folder: Path) -> dict:
    """Validate every score before using the private assignment."""
    rows = _rows(folder / "scores.csv", SCORES)
    for row in rows:
        _validate(row)
    key = json.loads((folder / "ab_key.json").read_text(encoding="utf-8"))["trials"]
    if len(rows) != len(key) or len(rows) % 2:
        raise ValueError("The score sheet is missing planned trials")
    groups = {policy: [] for policy in POLICIES}
    counts = Counter()
    for start in range(0, len(rows), 2):
        pair = key[start : start + 2]
        if (
            {r["policy"] for r in pair} != set(POLICIES)
            or {r["label"] for r in pair} != {"A", "B"}
            or [r["order"] for r in pair] != [1, 2]
            or any(pair[0][k] != pair[1][k] for k in ("pair", "start_id", "reset_seed"))
        ):
            raise ValueError("Invalid pairing in the private assignment")
        results = {}
        for row, assigned in zip(rows[start : start + 2], pair, strict=True):
            if any(row[k] != str(assigned[k]) for k in ASSIGNMENT):
                raise ValueError(f"Trial {row['trial']} does not match the original schedule")
            policy = assigned["policy"]
            groups[policy].append(row)
            results[policy] = row["result"]
        if "x" not in results.values():
            counts[results["base"], results["residual"]] += 1
    n = counts.total()
    gains, losses = counts["0", "1"], counts["1", "0"]
    return {
        **{k: _summary(v) for k, v in groups.items()},
        "paired": {
            "complete": n,
            "excluded": len(rows) // 2 - n,
            "residual_only": gains,
            "base_only": losses,
            "both_succeeded": counts["1", "1"],
            "both_failed": counts["0", "0"],
            "difference_percentage_points": 100 * (gains - losses) / n if n else None,
        },
    }


def full(path: Path) -> dict:
    """Each executor and policy combination has its own denominators."""
    groups = defaultdict(list)
    for row in _rows(path, FULL):
        if row["policy"] not in POLICIES or row["executor"] not in ("sync", "async"):
            raise ValueError("Expected base/residual and sync/async in the full-task sheet")
        _validate(row, full=True)
        groups[f"{row['policy']}_{row['executor']}"].append(row)
    report = {}
    for key, rows in groups.items():
        valid = [r for r in rows if r["result"] != "x"]
        previous = len(valid)
        stages = {}
        for stage in STAGES:
            passed = sum(r[stage] == "1" for r in valid)
            stages[stage] = {
                "overall": _rate(passed, len(valid)),
                "given_previous": _rate(passed, previous),
            }
            previous = passed
        report[key] = {**_summary(rows), "stages": stages}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("plan")
    create.add_argument("folder", type=Path)
    create.add_argument("--pairs", type=int, default=30)
    create.add_argument("--seed", type=int, required=True)
    create.add_argument("--full-trials", type=int, default=10)
    create.add_argument("--starts", type=Path, help="JSON object mapping held-out scene IDs to reset seeds")
    create.add_argument("--training-seeds", type=Path, help="JSON list of seeds to exclude")
    create.add_argument("--catalogue", type=Path, help="evaluation start catalogue from tools.sample_starts")
    create.add_argument("--calibration", type=Path, help="port.npz the catalogue was built with")
    commands.add_parser("score").add_argument("folder", type=Path)
    commands.add_parser("full").add_argument("sheet", type=Path)
    args = parser.parse_args()
    if args.command == "plan":
        starts = json.loads(args.starts.read_text()) if args.starts else None
        exclude = json.loads(args.training_seeds.read_text()) if args.training_seeds else []
        if args.catalogue:
            if args.starts or args.training_seeds or not args.calibration:
                parser.error("--catalogue needs --calibration and replaces --starts and --training-seeds")
            from ..executor.kinematics import ModelM, Port
            from .sample_starts import load

            data = load(args.catalogue, "evaluation", ModelM(), Port.load(args.calibration))
            starts = {item["id"]: item["seed"] for item in data["starts"]}
            exclude = data["excluded_seeds"]
        if not isinstance(exclude, list) or any(type(s) is not int for s in exclude):
            parser.error("Expected an integer list in --training-seeds")
        plan(args.folder, args.pairs, args.seed, args.full_trials, starts, exclude)
        print("Give the judge scores.csv only. Keep ab_key.json private until the scores are final.")
    else:
        result = score(args.folder) if args.command == "score" else full(args.sheet)
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
