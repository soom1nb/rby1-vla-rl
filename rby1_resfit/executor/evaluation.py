"""Bind blinded A/B assignments to recorded attempts, and export reviewed full-task attempts.

Evidence is the executor's cycle_log.jsonl. The judge sees only scores.csv and the videos it lists.
"""

import argparse
import csv
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..rl.train import digest
from ..tools import ab_assign as ab


def records(run: Path, stage: str) -> list[dict]:
    path = Path(run) / "cycle_log.jsonl"
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [r for r in rows if r.get("stage") == stage and r.get("result") in ("0", "1", "x")]


def neutral_note(record: dict) -> str:
    """No reason text: an error or limit message could name the residual and unblind the judge."""
    if record["result"] != "x":
        return ""
    return "operator x" if str(record.get("reason", "")).startswith("operator") else "system stop (see run log)"


def evidence(record: dict) -> dict:
    return {
        "result": record["result"],
        "failure_code": record.get("failure_code") or "",
        "steps": str(record.get("steps", "")),
        "safety_events": "F8" if record.get("failure_code") == "F8" else "",
        "front_video": record.get("front_video", ""),
        "left_video": record.get("left_video", ""),
        "note": neutral_note(record),
    }


def _publish(path: Path, fields, rows) -> None:
    with NamedTemporaryFile("w", dir=path.parent, newline="", delete=False) as file:
        writer = csv.DictWriter(file, fields)
        writer.writeheader()
        writer.writerows(rows)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, path)


class BlindSchedule:
    """Private runner over an ab_assign plan folder. Scores are written in order and bound to one setup."""

    def __init__(self, root: Path, refs: dict | None, binding: dict, prior: list[dict]):
        self.root = root
        self.path = root / "scores.csv"
        self.rows = ab._rows(self.path, ab.SCORES)
        self.key = json.loads((root / "ab_key.json").read_text())["trials"]
        if not self.key or len(self.key) != len(self.rows) or len(self.key) % 2:
            raise ValueError("Incomplete schedule")
        self.plan = digest(root / "ab_key.json")
        logged = {}
        for record in prior:
            if record.get("plan") != self.plan:
                continue
            if record["trial"] in logged:
                raise ValueError("Duplicate trial evidence")
            logged[record["trial"]] = record
        self.next = 0
        seen = set()
        for i, (row, item) in enumerate(zip(self.rows, self.key, strict=True)):
            if any(row[k] != str(item[k]) for k in ab.ASSIGNMENT):
                raise ValueError("Public and private schedules disagree")
            if row["result"]:
                ab._validate(row)
                if i != self.next:
                    raise ValueError("Out-of-order result")
                record = logged.pop(i + 1, None)
                if (
                    record is None
                    or record["mock"] != binding["mock"]
                    or any(str(record.get(k)) != row[k] for k in ab.ASSIGNMENT)
                    or any(row[k] != v for k, v in evidence(record).items())
                ):
                    raise ValueError("Prior score differs from recorded trial")
                if row["result"] != "x":
                    for field in ("front_video", "left_video"):
                        if not (root / row[field]).is_file():
                            raise ValueError("Missing prior trial video")
                self.next += 1
            elif any(row[k] for k in ab.OBSERVATIONS):
                raise ValueError("Incomplete prior score")
            if i % 2 == 0:
                pair = self.key[i : i + 2]
                if (
                    {r["label"] for r in pair} != {"A", "B"}
                    or {r["policy"] for r in pair} != set(ab.POLICIES)
                    or [r["order"] for r in pair] != [1, 2]
                    or any(r["pair"] != i // 2 + 1 or r["trial"] != i + j + 1 for j, r in enumerate(pair))
                    or item["start_id"] in seen
                    or any(r[k] != item[k] for r in pair for k in ("start_id", "reset_seed"))
                ):
                    raise ValueError("Invalid or repeated pair")
                seen.add(item["start_id"])
            if refs is not None and (
                item["start_id"] not in refs or refs[item["start_id"]]["seed"] != item["reset_seed"]
            ):
                raise ValueError("Start not in held-out catalogue")
        if logged:
            raise ValueError("Unscored prior trial. Review evidence before resuming.")
        self.sha = digest(self.path)
        binding = dict(binding, assignment=self.plan)
        lock = root / "evaluation_setup.json"
        if lock.exists():
            if json.loads(lock.read_text()) != binding:
                raise ValueError("Experiment setup changed between trials")
        else:
            if self.next:
                raise ValueError("Unbound prior scores")
            with lock.open("x") as f:
                json.dump(binding, f, indent=2)

    def record(self, record: dict) -> None:
        if record["trial"] != self.next + 1 or self.sha != digest(self.path):
            raise ValueError("Stale trial or concurrent edits")
        updated = dict(self.rows[self.next], **evidence(record))
        ab._validate(updated)
        self.rows[self.next] = updated
        _publish(self.path, ab.SCORES, self.rows)
        self.sha = digest(self.path)
        self.next += 1


def export_full(run: Path, output: Path, annotations: dict, mock: bool = False) -> dict:
    """A judge confirms the last completed stage after watching both camera feeds.

    `annotations` maps each attempt's video folder name to {"through": none|stage, "note": optional}.
    """
    rows = []
    chosen = [r for r in records(run, "full") if r["mock"] == mock]
    setups = {(r.get("code"), r.get("safety")) for r in chosen}
    actors = {r.get("actor_sha256") for r in chosen if r["mode"] != "base_only"}
    if len(setups) > 1 or len(actors) > 1:
        raise ValueError("Full-task records mix code, safety or residual checkpoints: use one --run per setup")
    for record in chosen:
        name = Path(record["front_video"]).parent.name if record.get("front_video") else record["name"]
        row = dict.fromkeys(ab.FULL, "")
        row.update(
            evidence(record),
            trial=str(len(rows) + 1),
            executor="sync",
            policy="base" if record["mode"] == "base_only" else "residual",
        )
        row["note"] = (name + " " + row["note"]).strip()
        if record["result"] != "x":
            review = annotations.get(name)
            if not review:
                raise ValueError(f"Review both videos for {name} and specify last stage")
            through = review["through"]
            if through not in ("none", *ab.STAGES):
                raise ValueError("Use none or a stage name")
            count = 0 if through == "none" else ab.STAGES.index(through) + 1
            row.update({key: str(int(i < count)) for i, key in enumerate(ab.STAGES)})
            if (
                record["result"] == "0"
                and through in ("none", "pickup", "head_grasp")
                and row["failure_code"] not in ("F7", "F8")
            ):
                if row["failure_code"] != ("F0" if not count else "F1"):
                    raise ValueError(f"Review early failure code for {name}")
            elif row["failure_code"] in ("F0", "F1"):
                raise ValueError(f"Failure code contradicts completed stages for {name}")
            row["note"] = (row["note"] + " " + review.get("note", "")).strip()
            step = record.get("alignment_step")
            if step is not None and step < record["steps"] and row["policy"] == "residual":
                row["residual_on_step"] = str(step)
            for k in ("front_video", "left_video"):
                if not row[k] or not (Path(run) / row[k]).is_file():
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
    full = cmds.add_parser("full", help="full.csv from robot_run full attempts and a stage review")
    full.add_argument("--run", type=Path, required=True, help="robot_run full --run folder")
    full.add_argument("--annotations", type=Path, required=True, help='JSON: {"<video folder>": {"through": "align"}}')
    full.add_argument("--output", type=Path, required=True)
    full.add_argument("--mock", action="store_true")
    args = p.parse_args()
    results = export_full(args.run, args.output, json.loads(args.annotations.read_text()), args.mock)
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
