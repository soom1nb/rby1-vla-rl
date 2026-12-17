"""Read-only screening of LeRobot v3 demonstrations for BC and offline RL.

Only *demonstrations* must be successful. Online RL failures are valid transitions
and must not be passed through this filter. No recording, robot or Hub imports.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from zipfile import BadZipFile

import numpy as np
import yaml

from .session_paths import session_meta_dir
from .validate_samples import timing_warning, validate_samples

CAMERAS = tuple(f"observation.images.{name}" for name in ("front", "left", "right"))
JOINTS = [f"{arm}_arm_{i}" for arm in ("right", "left") for i in range(7)] + [
    "right_gripper_0",
    "left_gripper_0",
]


CONFIG = Path(__file__).resolve().parents[1] / "configs/robot.yaml"
CONNECTOR_REPOS = ("local/rby1_connector_pilot", "local/rby1_connector_insertion")


def recording_repo(ids: set[str], target: str | None = None) -> str:
    """Keep a single recording ID, or explicitly assign custom sessions to a training split."""
    if not ids or any(not isinstance(i, str) or not re.fullmatch(r"[\w-]+/[\w-]+", i) for i in ids):
        raise ValueError("missing or invalid recording repo_id (expected owner/name)")
    if target is None:
        if len(ids) != 1:
            raise ValueError("different recording IDs: select --repo-id for sessions from the same split")
        return next(iter(ids))
    if target not in CONNECTOR_REPOS:
        raise ValueError(f"expected one of {CONNECTOR_REPOS}")
    if ids.intersection(CONNECTOR_REPOS) - {target}:
        raise ValueError("cannot combine or reassign pilot and production recordings")
    return target


def task_prompts(config: Path = CONFIG) -> tuple[str, frozenset[str]]:
    """The final prompt and the earlier prompts that QA accepts and rewrites to it (ADR-042)."""
    cfg = yaml.safe_load(Path(config).read_text())
    return cfg["task_prompt"], frozenset(cfg.get("legacy_task_prompts") or ())


def validate_episode(meta: dict, *, require_success: bool = True) -> None:
    """Fail closed on legacy default-true labels, missing provenance or invalid stages."""
    if not isinstance(meta, dict) or meta.get("mock") is not False:
        raise ValueError("mock or unknown recording mode")
    if meta.get("robot_model") != "m" or meta.get("robot_version") != "1.2":
        raise ValueError("expected verified RB-Y1 Model M v1.2")
    if meta.get("insert_hand") != "left":
        raise ValueError("expected left insertion")
    if require_success and (meta.get("outcome") != "success" or meta.get("success") is not True):
        raise ValueError("no explicitly confirmed success")
    events = meta.get("keys")
    # A stop key (q) aborts the episode unless its outcome was later set from the video (edit_stage_meta).
    reviewed = meta.get("outcome_source") == "manual"
    if not isinstance(events, list) or any(
        not isinstance(e, dict) or not isinstance(e.get("key"), str) or (e["key"] == "q" and not reviewed)
        for e in events
    ):
        raise ValueError("missing/invalid key log or aborted")
    for key in ("episode_index", "num_frames", "align_start_frame"):
        if type(meta.get(key)) is not int or meta[key] < 0:
            raise ValueError(f"invalid {key}")
    if meta.get("fps") != 30 or meta["align_start_frame"] >= meta["num_frames"] - 1:
        raise ValueError("expected 30 Hz and at least one alignment transition")
    if meta.get("demo_type") not in ("full", "align_only") or (
        meta["demo_type"] == "align_only" and meta["align_start_frame"] != 0
    ):
        raise ValueError("invalid demo_type or align_only start")


@dataclass
class Review:
    info: dict
    records: list[dict]
    approved: list[dict]
    excluded: dict[int, str]
    episodes: dict[int, dict] = field(default_factory=dict)

    def summary(self) -> dict:
        return {
            "source_episodes": len(self.records),
            "accepted_episodes": len(self.approved),
            "accepted_frames": sum(m["num_frames"] for m in self.approved),
            "accepted_ids": [m["episode_index"] for m in self.approved],
            "excluded": self.excluded,
            "task": self.approved[0]["task"] if self.approved else None,
            "recorded_tasks": dict(Counter(m["recorded_task"] for m in self.approved)),
            "episodes": self.episodes,
        }


def _load_v3(root: Path) -> tuple[dict, list[dict]]:
    import pyarrow.parquet as pq

    info = json.loads((root / "meta/info.json").read_text())
    if (info.get("codebase_version"), info.get("robot_type"), info.get("fps")) != (
        "v3.0",
        "rby1",
        30,
    ):
        raise ValueError("expected LeRobot v3.0 rby1 30 Hz")
    features = info["features"]
    for key in ("action", "observation.state"):
        if features[key].get("names") != JOINTS or features[key]["shape"] != [16]:
            raise ValueError(f"unexpected {key} layout")
    if {k for k, ft in features.items() if ft["dtype"] == "video"} != set(CAMERAS):
        raise ValueError("expected separate front, left and right video streams")

    records = []
    for path in sorted((root / "meta/episodes").glob("chunk-*/file-*.parquet")):
        records.extend(pq.read_table(path).to_pylist())
    records.sort(key=lambda r: r["episode_index"])
    if not records or len(records) != info["total_episodes"]:
        raise ValueError("inconsistent v3 episode count")
    last = 0
    for i, rec in enumerate(records):
        last += rec["length"]
        if (
            rec["episode_index"] != i
            or rec["length"] <= 0
            or rec["dataset_to_index"] != last
            or rec["dataset_from_index"] != last - rec["length"]
        ):
            raise ValueError(f"inconsistent v3 episode range at {i}")
    if last != info["total_frames"]:
        raise ValueError("inconsistent v3 frame count")
    return info, records


def _task_index(root: Path, tasks: list) -> int:
    """The episode's own task index: with more than one prompt in a dataset it is not 0 (D-05)."""
    import pandas as pd

    path = root / "meta/tasks.parquet"
    if not path.is_file():
        return 0
    table = pd.read_parquet(path)
    names = table["task"] if "task" in table.columns else table.index
    found = [int(i) for name, i in zip(names, table["task_index"], strict=True) if [name] == list(tasks)]
    if len(found) != 1:
        raise ValueError("episode task missing from meta/tasks.parquet")
    return found[0]


def read_frames(root: Path, rec: dict):
    """Read by original ID. An approved episode may start midway through a shard."""
    import pyarrow.parquet as pq

    chunk, file = rec["data/chunk_index"], rec["data/file_index"]
    path = root / f"data/chunk-{chunk:03d}/file-{file:03d}.parquet"
    frames = pq.read_table(path, filters=[("episode_index", "=", rec["episode_index"])])
    n = rec["length"]
    if (
        len(frames) != n
        or not np.array_equal(frames["frame_index"], np.arange(n))
        or not np.array_equal(frames["index"], np.arange(n) + rec["dataset_from_index"])
        or not np.allclose(frames["timestamp"], np.arange(n) / 30, atol=1e-5, rtol=0)
        or not np.all(np.asarray(frames["task_index"]) == _task_index(root, rec["tasks"]))
    ):
        raise ValueError("inconsistent parquet indices or timestamps")
    for key in ("observation.state", "action"):
        values = np.asarray(frames[key].to_pylist(), dtype=float)
        if values.shape != (n, 16) or not np.isfinite(values).all():
            raise ValueError(f"bad {key} values")
    return frames


def review_episodes(root: str | Path, *, meta_dir: str | Path | None = None) -> Review:
    root = Path(root).expanduser()
    folder = session_meta_dir(root, meta_dir)
    info, records = _load_v3(root)
    review = Review(info, records, [], {})
    final, legacy = task_prompts()
    for rec in records:
        i = rec["episode_index"]
        entry = review.episodes[i] = {"status": "excluded"}
        try:
            meta = json.loads((folder / f"episodes/episode_{i:06d}.json").read_text())
            if isinstance(meta, dict):
                entry.update(recorded_task=meta.get("original_task", meta.get("task")), task_order=meta.get("task_order"))
            validate_episode(meta)
            torque_file = f"torque/episode_{i:06d}.npz"
            if (
                meta["episode_index"] != i
                or meta["num_frames"] != rec["length"]
                or rec["tasks"] != [meta["task"]]
                or meta["torque_file"] != torque_file
            ):
                raise ValueError("v3/sidecar mismatch")
            recorded = meta.get("original_task", meta["task"])  # unify_task retains the original prompt
            order = meta.get("task_order")
            if order == "legacy":
                if recorded == final:
                    raise ValueError("old task order conflicts with final prompt (ADR-044)")
                raise ValueError("recorded in the old task order (ADR-044)")
            if order not in (None, "final"):
                raise ValueError("invalid task_order")
            if any(t != final and t not in legacy for t in (meta["task"], recorded)):
                raise ValueError("task prompt is neither task_prompt nor a listed legacy prompt")
            if (recorded != final or meta["task"] != final) and order != "final":
                raise ValueError("legacy prompt: set task_order with edit_stage_meta --task-order final|legacy")
            frames = read_frames(root, rec)
            with np.load(folder / torque_file, allow_pickle=False) as z:
                validate_samples(meta, z)
                warning = timing_warning(meta, z)
                arms = np.r_[z["right_arm_idx"], z["left_arm_idx"]]
                state = np.asarray(frames["observation.state"].to_pylist())
                if not np.allclose(z["position"][:, arms], state[:, :14], rtol=0, atol=1e-6):
                    raise ValueError("recorded arm positions do not match sidecar")
            review.approved.append(dict(meta, task=final, recorded_task=recorded))
            entry.update(status="accepted", prompt="final" if recorded == final else "unified to task_prompt")
            if warning:
                entry["timing_warning"] = warning
        except (OSError, ValueError, KeyError, TypeError, BadZipFile, EOFError) as exc:
            review.excluded[i] = entry["reason"] = str(exc)
    return review


def select_episodes(root: str | Path, *, meta_dir: str | Path | None = None) -> list[dict]:
    """Return approved original metadata, in episode_index order, with task set to the final prompt."""
    review = review_episodes(root, meta_dir=meta_dir)
    if not review.approved:
        raise ValueError(f"No eligible demonstrations: {review.excluded}")
    return review.approved


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--meta-dir", type=Path)
    args = parser.parse_args()
    result = review_episodes(args.source, meta_dir=args.meta_dir)
    print(json.dumps(result.summary(), ensure_ascii=False, indent=2))
    if not result.approved:
        raise SystemExit(1)
