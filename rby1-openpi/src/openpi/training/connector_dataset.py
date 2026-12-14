"""Local RB-Y1 connector datasets. Verify selection before LeRobot can fall back to the Hub."""

import hashlib
import json
import logging
import os
from pathlib import Path

REPOS = {"local/rby1_connector_insertion_v21", "local/rby1_connector_pilot_v21"}


def dataset_root(repo_id: str) -> Path:
    if repo_id not in REPOS or not os.environ.get("HF_LEROBOT_HOME"):
        raise ValueError("Set HF_LEROBOT_HOME to the approved v2.1 dataset parent containing local/")
    return Path(os.environ["HF_LEROBOT_HOME"]).expanduser() / repo_id


def selection_id(repo_id: str) -> str:
    path = dataset_root(repo_id) / "meta/resfit_selection.json"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_dataset(repo_id: str) -> int:
    """Check train split, file list, provenance, episode numbering and frame counts."""
    root = dataset_root(repo_id)
    meta = root / "meta"
    info = json.loads((meta / "info.json").read_text())
    manifest = json.loads((meta / "resfit_selection.json").read_text())
    episodes = [json.loads(line) for line in (meta / "episodes.jsonl").read_text().splitlines()]
    tasks = [json.loads(line) for line in (meta / "tasks.jsonl").read_text().splitlines()]
    stats = [json.loads(line) for line in (meta / "episodes_stats.jsonl").read_text().splitlines()]
    mapping = manifest["mapping"]
    n = len(mapping)
    frames = sum(m["length"] for m in mapping)
    ids = [m["source_episode"] for m in mapping]
    if (
        not n
        or ids != sorted(set(ids))
        or ids != manifest["accepted_ids"]
        or ids[0] < 0
        or ids[-1] >= manifest["source_episodes"]
        or len(tasks) != 1
        or tasks[0]["task_index"] != 0
        or [entry["episode_index"] for entry in stats] != list(range(n))
        or manifest["source_repo_id"] + "_v21" != repo_id
        or info["codebase_version"] != "v2.1"
        or info["splits"] != {"train": f"0:{n}"}
        or not len(episodes) == info["total_episodes"] == n == manifest["accepted_episodes"]
        or not info["total_frames"] == frames == manifest["accepted_frames"]
        or len(list((root / "data").rglob("*.parquet"))) != n
    ):
        raise ValueError(f"Invalid RB-Y1 selection: {root}")
    for i, (m, ep) in enumerate(zip(mapping, episodes, strict=True)):
        names = {"episode_index": i, "episode_chunk": i // info["chunks_size"]}
        path = root / info["data_path"].format(**names)
        if (
            m["mock"] is not False
            or m["outcome"] != "success"
            or m["insert_hand"] != "left"
            or not ep["episode_index"] == m["episode_index"] == i
            or ep["length"] != m["length"]
            or ep["tasks"] != [tasks[0]["task"]]
            or stats[i]["stats"]["action"]["count"] != [ep["length"]]
            or m["parquet_sha256"] != hashlib.sha256(path.read_bytes()).hexdigest()
        ):
            raise ValueError(f"Invalid RB-Y1 episode {i}")
        for camera in ("front", "left", "right"):
            video = root / info["video_path"].format(video_key=f"observation.images.{camera}", **names)
            if not video.is_file():
                raise FileNotFoundError(video)
    logging.info("RB-Y1 %s: selected %d/%d episodes (%d frames)", repo_id, n, manifest["source_episodes"], frames)
    return frames
