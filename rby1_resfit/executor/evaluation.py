"""Bind blinded assignments to real trial evidence and export reviewed full tasks."""

import argparse
import csv
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..rl.train import digest
from ..tools import ab_assign as ab
from ..tools.sample_starts import load
from .kinematics import ModelM, Port


def evidence(trial):
    return {
        "result": str(trial["result"]),
        "failure_code": trial.get("failure", ""),
        "steps": str(trial.get("steps", 0)),
        "front_video": trial.get("front_video", ""),
        "left_video": trial.get("left_video", ""),
        "safety_events": "F8"
        if trial.get("failure") == "F8" or trial.get("safety_stop")
        else "",
        "note": trial.get("reason", ""),
    }


def _publish(path, fields, rows):
    with NamedTemporaryFile("w", dir=path.parent, newline="", delete=False) as file:
        writer = csv.DictWriter(file, fields)
        writer.writeheader()
        writer.writerows(rows)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, path)


class BlindSchedule:
    """Private runner. The judge sees labels, reset IDs, results and neutral video paths."""

    def __init__(self, root, refs, binding):
        self.path = root / "scores.csv"
        self.rows = ab._rows(self.path, ab.SCORES)
        self.key = json.loads((root / "ab_key.json").read_text())["trials"]
        if not self.key or len(self.key) != len(self.rows) or len(self.key) % 2:
            raise ValueError("Incomplete schedule")
        self.next = 0
        prior = {}
        for file in (root / "attempts").glob("blind_*/summary.json"):
            trial = json.loads(file.read_text())
            number = int(trial["id"])
            if number in prior:
                raise ValueError("Duplicate trial evidence")
            prior[number] = trial
        seen = set()
        for i, (row, item) in enumerate(zip(self.rows, self.key, strict=True)):
            if any(row[k] != str(item[k]) for k in ab.ASSIGNMENT):
                raise ValueError("Public and private schedules disagree")
            if row["result"]:
                ab._validate(row)
                if i != self.next:
                    raise ValueError("Out-of-order result")
                logged = prior.pop(i + 1, None)
                if (
                    not logged
                    or logged["mock"] != binding["mock"]
                    or any(
                        str(logged[k]) != row[k] for k in ab.ASSIGNMENT if k != "trial"
                    )
                    or any(row[k] != v for k, v in evidence(logged).items())
                ):
                    raise ValueError("Prior score differs from recorded trial")
                if row["result"] != "x":
                    for field in ("front_video", "left_video"):
                        if not (root / row[field]).is_file():
                            raise ValueError("Missing prior trial video")
                self.next += 1
            else:
                if any(row[k] for k in ab.OBSERVATIONS):
                    raise ValueError("Incomplete prior score")
            if i % 2 == 0:
                pair = self.key[i : i + 2]
                if (
                    {r["label"] for r in pair} != {"A", "B"}
                    or {r["policy"] for r in pair} != set(ab.POLICIES)
                    or [r["order"] for r in pair] != [1, 2]
                    or any(
                        r["pair"] != i // 2 + 1 or r["trial"] != i + j + 1
                        for j, r in enumerate(pair)
                    )
                    or item["start_id"] in seen
                    or any(
                        r[k] != item[k]
                        for r in pair
                        for k in ("start_id", "reset_seed")
                    )
                ):
                    raise ValueError("Invalid or repeated pair")
                seen.add(item["start_id"])
            if refs is not None and (
                item["start_id"] not in refs
                or refs[item["start_id"]]["seed"] != item["reset_seed"]
            ):
                raise ValueError("Start not in held-out catalogue")
        if prior:
            raise ValueError("Unscored prior trial. Review evidence before resuming.")
        self.sha = digest(self.path)
        binding = dict(binding, assignment=digest(root / "ab_key.json"))
        lock = root / "evaluation_setup.json"
        if lock.exists():
            if json.loads(lock.read_text()) != binding:
                raise ValueError("Experiment setup changed between trials")
        else:
            if self.next:
                raise ValueError("Unbound prior scores")
            with lock.open("x") as f:
                json.dump(binding, f, indent=2)

    def record(self, trial):
        row = self.rows[self.next]
        if int(trial["id"]) != self.next + 1 or self.sha != digest(self.path):
            raise ValueError("Stale trial or concurrent edits")
        updated = dict(row, **evidence(trial))
        ab._validate(updated)
        self.rows[self.next] = updated
        _publish(self.path, ab.SCORES, self.rows)
        self.sha = digest(self.path)
        self.next += 1


def export_full(root, output, annotations, mock=False):
    """A judge confirms the last completed stage after watching both camera feeds."""
    rows = []
    for path in sorted((root / "attempts").glob("full_*/result.json")):
        trial = json.loads(path.read_text())
        if trial["mock"] != mock:
            continue
        outcome = str(trial["result"])
        row = dict.fromkeys(ab.FULL, "")
        row.update(
            evidence(trial),
            trial=str(len(rows) + 1),
            executor="sync",
            policy="base" if trial["mode"] == "base_only" else "residual",
        )
        row["note"] = path.parent.name + " " + row["note"]
        if outcome != "x":
            review = annotations.get(path.parent.name)
            if not review:
                raise ValueError(
                    f"Review both videos for {path.parent.name} and specify last stage"
                )
            through = review["through"]
            if through not in ("none", *ab.STAGES):
                raise ValueError("Use none or a stage name")
            count = 0 if through == "none" else ab.STAGES.index(through) + 1
            row.update({key: str(int(i < count)) for i, key in enumerate(ab.STAGES)})
            if (
                outcome == "0"
                and through in ("none", "pickup", "head_grasp")
                and row["failure_code"] not in ("F7", "F8")
            ):
                expected = "F0" if not count else "F1"
                if row["failure_code"] != expected:
                    raise ValueError(
                        f"Review early failure code for {path.parent.name}"
                    )
            elif row["failure_code"] in ("F0", "F1"):
                raise ValueError(
                    f"Failure code contradicts completed stages for {path.parent.name}"
                )
            row["note"] = (row["note"] + " " + review.get("note", "")).strip()
            step = trial.get("alignment_step")
            if (
                step is not None
                and step < trial["steps"]
                and row["policy"] == "residual"
            ):
                row["residual_on_step"] = str(step)
            for k in ("front_video", "left_video"):
                if not (root / row[k]).is_file():
                    raise ValueError(f"Missing {k}")
        ab._validate(row, full=True)
        rows.append(row)
    if not rows:
        raise ValueError("No matching full task attempts")
    ab._sheet(output, ab.FULL, rows)
    return ab.full(output)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    cmds = p.add_subparsers(dest="cmd", required=True)
    plan = cmds.add_parser("plan")
    plan.add_argument("--catalogue", type=Path, required=True)
    plan.add_argument("--calibration", type=Path, required=True)
    plan.add_argument("--pairs", type=int, default=30)
    plan.add_argument("--seed", type=int, required=True)
    plan.add_argument("--run", type=Path, required=True)
    full = cmds.add_parser("full")
    full.add_argument("--run", type=Path, required=True)
    full.add_argument("--annotations", type=Path, required=True)
    full.add_argument("--output", type=Path, required=True)
    full.add_argument("--mock", action="store_true")
    args = p.parse_args()
    if args.cmd == "plan":
        data = load(args.catalogue, "evaluation", ModelM(), Port.load(args.calibration))
        starts = {item["id"]: item["seed"] for item in data["starts"]}
        ab.plan(
            args.run,
            args.pairs,
            args.seed,
            starts=starts,
            training_seeds=data["excluded_seeds"],
        )
        print("Share only scores.csv and the listed videos with the judge.")
    else:
        results = export_full(
            args.run, args.output, json.loads(args.annotations.read_text()), args.mock
        )
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
