# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""RB-Y1 adaptation: approved local v3 demonstrations -> a NEW v2.1 dataset.

Run as a module from the rb repository root. No Hub access, in-place conversions,
force flag, backup rotation, or recursive deletion of existing paths.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import tempfile
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from rby1_resfit.data.qa_episodes import CAMERAS, read_frames, recording_repo, review_episodes

DATA = "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
VIDEO = "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
STATS = ("min", "max", "mean", "std", "count")


def _json(path: Path, value) -> None:
    path.write_text(
        json.dumps(value, allow_nan=False, ensure_ascii=False, indent=2) + "\n"
    )


def _lines(path: Path, rows) -> None:
    with path.open("x") as f:
        for row in rows:
            f.write(json.dumps(row, allow_nan=False, ensure_ascii=False) + "\n")


def _numeric_stats(values) -> dict:
    a = np.asarray(values, dtype=np.float64).reshape(len(values), -1)
    return {
        "min": a.min(axis=0).tolist(),
        "max": a.max(axis=0).tolist(),
        "mean": a.mean(axis=0).tolist(),
        "std": a.std(axis=0).tolist(),
        "count": [len(a)],
    }


def _aggregate(rows: list[dict]) -> dict:
    """Combine only selected episodes, including between-episode variance."""
    result = {}
    for key in rows[0]:
        s = {k: np.asarray([r[key][k] for r in rows], dtype=np.float64) for k in STATS}
        counts = s["count"][:, 0]
        if np.any(counts <= 0) or any(not np.isfinite(x).all() for x in s.values()):
            raise ValueError(f"invalid episode statistics for {key}")
        mean = np.average(s["mean"], weights=counts, axis=0)
        var = np.average(
            s["std"] ** 2 + (s["mean"] - mean) ** 2, weights=counts, axis=0
        )
        result[key] = {
            "min": s["min"].min(axis=0).tolist(),
            "max": s["max"].max(axis=0).tolist(),
            "mean": mean.tolist(),
            "std": np.sqrt(var).tolist(),
            "count": [int(counts.sum())],
        }
    return result


def _extract_video(
    src: Path, dst: Path, first: int, length: int, shape: list[int]
) -> None:
    """Split at frame boundaries even inside a GOP. Never stream-copy a previous demo."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    height, width, channels = shape
    if channels != 3:
        raise ValueError(f"expected RGB camera: {src}")
    with av.open(str(src)) as source, av.open(str(dst), "w") as output:
        video = source.streams.video[0]
        if (video.height, video.width) != (height, width):
            raise ValueError(f"incorrect camera size in {src}")
        if first:
            source.seek(
                int(Fraction(first, 30) / video.time_base), stream=video, backward=True
            )
        stream = output.add_stream("libx264", rate=30)
        stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
        stream.options = {"crf": "0", "preset": "ultrafast", "g": "30"}
        written = 0
        for frame in source.decode(video):
            pos = float(frame.pts * frame.time_base * 30)
            if pos < first - 0.5:
                continue  # Keyframe preroll.
            if abs(pos - first - written) > 0.1:
                raise ValueError(f"video timestamp mismatch in {src} at {pos}")
            frame.pts, frame.time_base = written, Fraction(1, 30)
            output.mux(stream.encode(frame))
            written += 1
            if written == length:
                break
        output.mux(stream.encode())
        if written != length:
            raise ValueError(f"short video in {src}: {written} vs {length}")
    with av.open(str(dst)) as check:
        encoded = check.streams.video[0]
        if (
            encoded.frames != length
            or encoded.start_time != 0
            or encoded.average_rate != 30
        ):
            raise ValueError(f"bad output video timing: {dst}")


def _video_ranges(records: list[dict]) -> None:
    """Verify raw cuts against every episode including excluded neighbors."""
    offsets = {}
    for rec in records:
        for key in CAMERAS:
            prefix = f"videos/{key}/"
            src = key, rec[prefix + "chunk_index"], rec[prefix + "file_index"]
            start, stop = offsets.get(src, 0), offsets.get(src, 0) + rec["length"]
            for which, index in (("from", start), ("to", stop)):
                if not math.isclose(
                    rec[prefix + which + "_timestamp"] * 30, index, abs_tol=0.1
                ):
                    raise ValueError(f"non-contiguous v3 video ranges: {src}")
            offsets[src] = stop


def _write_subset(source: Path, out: Path, review, repo_id: str) -> dict:
    info = review.info
    meta = out / "meta"
    meta.mkdir()
    task = review.approved[0]["task"]
    if any(m["task"] != task for m in review.approved):
        raise ValueError("expected one connector task")
    _lines(meta / "tasks.jsonl", [{"task_index": 0, "task": task}])
    _video_ranges(review.records)
    chunks = info["chunks_size"]
    episodes, stats, mapping = [], [], []
    frame_offset = 0
    for new, sidecar in enumerate(review.approved):
        old = sidecar["episode_index"]
        rec = review.records[old]
        n = rec["length"]
        table = read_frames(source, rec)
        for col, values in (
            # read_frames has checked each original task_index against its v3 prompt.
            ("task_index", np.zeros(n, dtype=np.int64)),
            ("episode_index", np.full(n, new)),
            ("index", np.arange(n) + frame_offset),
        ):
            idx = table.schema.get_field_index(col)
            field = table.schema.field(idx)
            table = table.set_column(idx, field, pa.array(values, type=field.type))
        names = {"episode_index": new, "episode_chunk": new // chunks}
        path = out / DATA.format(**names)
        path.parent.mkdir(parents=True, exist_ok=True)
        # datasets 4.x writes a "List" schema and a fingerprint for the original
        # shard. OpenPI pins datasets 3.6, which needs to infer Sequence from
        # Arrow's fixed-size lists after the rows and indices have changed.
        table = table.replace_schema_metadata(None)
        pq.write_table(table, path)
        per_ep = {
            key: _numeric_stats(table[key].to_pylist()) for key in table.column_names
        }
        for camera in CAMERAS:
            prefix = f"videos/{camera}/"
            chunk, file = rec[prefix + "chunk_index"], rec[prefix + "file_index"]
            src = source / f"videos/{camera}/chunk-{chunk:03d}/file-{file:03d}.mp4"
            dst = out / VIDEO.format(video_key=camera, **names)
            start = round(rec[prefix + "from_timestamp"] * 30)
            _extract_video(src, dst, start, n, info["features"][camera]["shape"])
            # These are per-episode RGB samples taken by the recorder before encoding.
            per_ep[camera] = {k: rec[f"stats/{camera}/{k}"] for k in STATS}
        stats.append({"episode_index": new, "stats": per_ep})
        episodes.append({"episode_index": new, "length": n, "tasks": [task]})
        mapping.append(
            {
                "source_episode": old,
                "recording_repo_id": sidecar.get("source_repo_id", sidecar["repo_id"]),
                "recording_session": Path(
                    sidecar.get("source_dataset_root") or sidecar.get("dataset_root") or source
                ).name,
                "recording_episode": sidecar.get("source_episode_index", old),
                "recorded_task": sidecar["recorded_task"],
                "task_order": sidecar.get("task_order"),
                "episode_index": new,
                "length": n,
                "parquet_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                **{
                    k: sidecar[k]
                    for k in (
                        "demo_type",
                        "align_start_frame",
                        "mock",
                        "outcome",
                        "insert_hand",
                    )
                },
            }
        )
        frame_offset += n

    count = len(episodes)
    _lines(meta / "episodes.jsonl", episodes)
    _lines(meta / "episodes_stats.jsonl", stats)
    _json(meta / "stats.json", _aggregate([r["stats"] for r in stats]))
    manifest = dict(
        review.summary(),
        source=str(source),
        source_repo_id=repo_id,  # canonical v3 split expected by the OpenPI loader
        recording_repo_ids=sorted({m["recording_repo_id"] for m in mapping}),
        mapping=mapping,
    )
    _json(meta / "resfit_selection.json", manifest)
    info = dict(
        info,
        codebase_version="v2.1",
        data_path=DATA,
        video_path=VIDEO,
        total_tasks=1,
        total_episodes=count,
        total_frames=frame_offset,
        total_chunks=math.ceil(count / chunks),
        total_videos=count * len(CAMERAS),
        splits={"train": f"0:{count}"},
    )
    info.pop("data_files_size_in_mb", None)
    info.pop("video_files_size_in_mb", None)
    for key, ft in info["features"].items():
        if key in CAMERAS:
            ft["info"].update(
                {
                    "video.codec": "h264",
                    "video.pix_fmt": "yuv420p",
                    "video.crf": 0,
                    "video.preset": "ultrafast",
                    "video.g": 30,
                }
            )
        else:
            ft.pop("fps", None)
    _json(meta / "info.json", info)
    return manifest


def convert_dataset(
    source: Path | str, destination: Path | str, *, meta_dir: Path | None = None
) -> dict:
    """Publish to a fresh path. Leave all inputs and existing outputs untouched."""
    source = Path(source).expanduser().resolve(strict=True)
    dest = Path(destination).expanduser()
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    dest = dest.resolve()
    protected = (
        source,
        *(
            source.with_name(source.name + s)
            for s in ("_resfit_meta", "_v3.0", "_v2.1")
        ),
    )
    if meta_dir is not None:
        protected = (*protected, meta_dir.expanduser())
    if any(dest.is_relative_to(p.resolve()) for p in protected):
        raise ValueError("destination must be outside raw data, metadata and backups")
    review = review_episodes(source, meta_dir=meta_dir)
    if not review.approved:
        raise ValueError(f"No eligible demonstrations: {review.excluded}")
    recorded = recording_repo({m.get("repo_id") for m in review.approved})
    if dest.parent.name != "local" or not dest.name.endswith("_v21"):
        raise ValueError("destination must end in /local/rby1_connector_{pilot,insertion}_v21")
    repo = recording_repo({recorded}, "local/" + dest.name.removesuffix("_v21"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".converting-") as tmp:
        tmp = Path(tmp)
        result = _write_subset(source, tmp, review, repo)
        # Exclusive creation before publishing avoids replacing even an empty directory.
        dest.mkdir()
        for subdir in ("data", "videos", "meta"):
            (tmp / subdir).rename(dest / subdir)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--meta-dir", type=Path)
    report = convert_dataset(**vars(parser.parse_args()))
    print(json.dumps(report, ensure_ascii=False, indent=2))
