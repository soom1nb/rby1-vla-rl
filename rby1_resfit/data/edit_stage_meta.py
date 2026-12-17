"""Edit one episode's stage JSON after recording (last episode marks, QA fixes).

python -m rby1_resfit.data.edit_stage_meta (--source SESSION | --meta-dir DIR) --episode N
    [--success true|false] [--note TEXT] [--align-start-frame F] [--task-order final|legacy]

--task-order records which hand order an episode recorded with a legacy prompt
followed. QA unifies the prompt of final-order episodes and excludes the rest (ADR-044).
An episode ended with the stop key (q, recorded as aborted) can be labelled after its video
has been reviewed; the label is marked outcome_source=manual. Timed-out episodes stay as they are.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rby1_resfit.data.session_paths import session_meta_dir
from rby1_resfit.data.stage_recorder import _write_json


def main() -> None:
    ap = argparse.ArgumentParser()
    location = ap.add_mutually_exclusive_group(required=True)
    location.add_argument("--source", type=Path, help="Recording session folder (new or legacy layout)")
    location.add_argument("--meta-dir", type=Path, help="Explicit directory containing episodes/")
    ap.add_argument("--episode", type=int, required=True)
    result = ap.add_mutually_exclusive_group()
    result.add_argument("--success", choices=["true", "false"])
    result.add_argument("--outcome", choices=["success", "failure", "unreviewed", "timeout", "aborted"])
    ap.add_argument("--note")
    ap.add_argument("--align-start-frame", type=int)
    ap.add_argument("--task-order", choices=["final", "legacy"])
    args = ap.parse_args()
    folder = session_meta_dir(args.source) if args.source is not None else args.meta_dir.expanduser()
    path = folder / "episodes" / f"episode_{args.episode:06d}.json"
    meta = json.loads(path.read_text())
    if meta["episode_index"] != args.episode:
        raise SystemExit("episode_index mismatch")
    if args.note is not None:
        meta["note"] = args.note
    if args.task_order is not None:
        meta["task_order"] = args.task_order
    if args.align_start_frame is not None:
        if not 0 <= args.align_start_frame < meta["num_frames"] - 1:
            raise SystemExit("align_start_frame requires a following observation")
        if meta["demo_type"] == "align_only" and args.align_start_frame != 0:
            raise SystemExit("align_only starts at frame 0")
        meta["align_start_frame"] = args.align_start_frame
        meta["align_start_source"] = "manual"
    outcome = args.outcome
    if args.success is not None:
        outcome = "success" if args.success == "true" else "failure"
    if outcome is not None:
        if meta.get("outcome") == "timeout":
            raise SystemExit("cannot relabel a timed-out recording")
        if meta.get("outcome") == "aborted" or any(k.get("key") == "q" for k in meta["keys"]):
            print("[edit] 중단 키(q)로 끝난 에피소드다. 영상으로 확인한 판정만 기록한다", flush=True)
        meta["outcome_source"] = "manual"
        if outcome == "success":
            a = meta.get("align_start_frame")
            if type(a) is not int or not 0 <= a < meta["num_frames"] - 1:
                raise SystemExit("confirm alignment before approving success")
        meta["outcome"] = outcome
    # Legacy recordings used an optimistic default. Never promote them on note edits.
    meta["success"] = meta.setdefault("outcome", "unreviewed") == "success"
    _write_json(path, meta)
    print(
        json.dumps(
            {
                k: meta.get(k)
                for k in (
                    "episode_index",
                    "align_start_frame",
                    "align_start_source",
                    "outcome",
                    "success",
                    "note",
                    "task_order",
                    "outcome_source",
                )
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
