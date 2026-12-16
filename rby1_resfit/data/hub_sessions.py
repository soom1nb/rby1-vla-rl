"""Archive complete recording sessions on a Hugging Face dataset repo.

python -m rby1_resfit.data.hub_sessions upload --repo-id ORG/NAME --source SESSION
python -m rby1_resfit.data.hub_sessions download --repo-id ORG/NAME --output DIR [--session NAME]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from huggingface_hub import CommitOperationAdd, DatasetCard, HfApi

from .session_paths import RESFIT_META, session_meta_dir

MANIFEST = "session.json"


def _name(value: str) -> str:
    # A single folder component, also safe for snapshot_download's glob filter.
    if not re.fullmatch(r"[\w-][\w .#-]*", value) or value.endswith((" ", ".")):
        raise ValueError(f"Invalid session name {value!r}. Specify a folder name with --session.")
    return value


def _json(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _file(root: Path, relative: str) -> Path:
    path = root / relative
    if not path.is_relative_to(root) or path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f"Expected a regular file inside the session: {relative}")
    if path.stat().st_size == 0:
        raise ValueError(f"Empty file: {relative}")
    return path


def _payload(root: Path, meta_dir: Path | None) -> tuple[int, dict[str, Path | bytes]]:
    """Follow v3 episode references. Never recursively publish unrelated local files."""
    import pyarrow.parquet as pq

    side = session_meta_dir(root, meta_dir)
    if side.is_symlink():
        raise ValueError("Use the actual metadata directory instead of a symlink")
    side = side.resolve(strict=True)
    files: dict[str, Path | bytes] = {}
    for name in ("meta/info.json", "meta/stats.json", "meta/tasks.parquet"):
        files[name] = _file(root, name)
    info = json.loads((root / "meta/info.json").read_text())
    count = info["total_episodes"]
    if info["codebase_version"] != "v3.0" or type(count) is not int or count < 1:
        raise ValueError("Expected a finalized non-empty LeRobot v3 recording")
    videos = [key for key, spec in info["features"].items() if spec["dtype"] == "video"]
    if any(not re.fullmatch(r"[\w.-]+", key) or key in (".", "..") for key in videos):
        raise ValueError("Invalid video feature name")
    # Only upload referenced data and video chunks, even after an interrupted recording.
    streams = {"data": "parquet", **{f"videos/{key}": "mp4" for key in videos}}
    columns = ["episode_index", "length", "tasks"]
    columns += [f"{stream}/{key}_index" for stream in streams for key in ("chunk", "file")]
    seen = set()
    frames = 0
    for path in sorted((root / "meta/episodes").glob("chunk-*/file-*.parquet")):
        rel = path.relative_to(root).as_posix()
        if not re.fullmatch(r"meta/episodes/chunk-\d+/file-\d+\.parquet", rel):
            continue
        files[rel] = _file(root, rel)
        for row in pq.read_table(path, columns=columns).to_pylist():
            i = row["episode_index"]
            if not 0 <= i < count or i in seen:
                raise ValueError(f"Unexpected or duplicate episode {i}")
            seen.add(i)
            frames += row["length"]
            for stream, suffix in streams.items():
                chunk, part = row[f"{stream}/chunk_index"], row[f"{stream}/file_index"]
                key = f"{stream}/chunk-{chunk:03d}/file-{part:03d}.{suffix}"
                if key not in files:
                    files[key] = _file(root, key)
            ep = f"episodes/episode_{i:06d}.json"
            meta = json.loads(_file(side, ep).read_text())
            if (meta["episode_index"], meta["num_frames"], meta["fps"], [meta["task"]]) != (
                i,
                row["length"],
                info["fps"],
                row["tasks"],
            ):
                raise ValueError(f"LeRobot and resfit_meta disagree at episode {i}")
            if info["robot_type"] == "rby1" or meta.get("torque_file"):
                npz = f"torque/episode_{i:06d}.npz"
                if meta.get("torque_file") != npz:
                    raise ValueError(f"Unexpected telemetry filename at episode {i}")
                files[f"{RESFIT_META}/{npz}"] = _file(side, npz)
            # Keep local provenance private. The converter only uses the folder name.
            for field in ("dataset_root", "source_dataset_root"):
                if meta.get(field):
                    meta[field] = Path(meta[field]).name
            meta["note"] = ""
            files[f"{RESFIT_META}/{ep}"] = _json(meta)
    if len(seen) != count or frames != info["total_frames"]:
        raise ValueError("Incomplete v3 episode index or frame count")
    return count, files


def _existing(api: HfApi, repo_id: str, revision: str, path: str) -> Path:
    return Path(api.hf_hub_download(repo_id, path, repo_type="dataset", revision=revision))


def _check_append(old: dict, new: dict, remote_files: set[str]) -> None:
    """Allow a resumed recording to extend its own session, never replace another session."""
    prior = old["sha256"]
    if (
        not prior
        or remote_files != set(prior) | {MANIFEST}
        or old["episodes"] >= new["episodes"]
        or not prior.keys() <= new["sha256"].keys()
        or any(new["sha256"][k] != v for k, v in prior.items() if k.startswith(f"{RESFIT_META}/"))
    ):
        raise FileExistsError("HF session conflicts with this recording. Use upload --session NEW_NAME.")


def upload_session(
    root: Path,
    repo_id: str,
    *,
    meta_dir: Path | None = None,
    session: str | None = None,
    private: bool = True,
    tags: list[str] | None = None,
) -> str:
    """Commit one complete session. Use the previous HEAD as a concurrency guard."""
    root = Path(root).expanduser().resolve(strict=True)
    name = _name(root.name if session is None else session)
    prefix = f"sessions/{name}/"
    count, files = _payload(root, meta_dir)
    print(f"[hub] {repo_id}/{prefix} 업로드 준비 ({count}개 에피소드)", flush=True)
    api = HfApi()
    api.create_repo(repo_id, repo_type="dataset", private=private, exist_ok=True)
    info = api.repo_info(repo_id, repo_type="dataset")
    if private and info.private is not True:
        raise PermissionError("공개 HF 저장소다. 비공개 저장소를 지정하거나 공개 업로드를 명시한다.")
    if not info.sha or info.siblings is None:
        raise ValueError("Cannot verify remote dataset revision and files")
    paths = {item.rfilename for item in info.siblings}
    previous = {p[len(prefix) :] for p in paths if p.startswith(prefix)}
    ops = [CommitOperationAdd(prefix + key, src) for key, src in files.items()]
    # Reuse the hashes the Hub client already computed, without copying large videos.
    hashes = {key: op.upload_info.sha256.hex() for key, op in zip(files, ops, strict=True)}
    if previous:
        if MANIFEST not in previous:
            raise FileExistsError(f"Existing untracked HF folder {prefix}. Use upload --session NEW_NAME.")
        old = json.loads(_existing(api, repo_id, info.sha, prefix + MANIFEST).read_text())
        tags = list(dict.fromkeys([*old.get("tags", []), *(tags or [])]))
    manifest = {"episodes": count, "sha256": hashes, "tags": tags or []}
    if previous:
        if old == manifest and previous == set(files) | {MANIFEST}:
            print(f"[hub] 이미 같은 세션이 있다. {repo_id}/{prefix}")
            return info.sha
        _check_append(old, manifest, previous)
    ops.append(CommitOperationAdd(prefix + MANIFEST, _json(manifest)))
    if tags:
        card = DatasetCard(
            _existing(api, repo_id, info.sha, "README.md").read_text()
            if "README.md" in paths
            else "---\ntags: []\n---\n# RB-Y1 sessions\n"
        )
        card.data.tags = list(dict.fromkeys([*(getattr(card.data, "tags", None) or []), *tags]))
        ops.append(CommitOperationAdd("README.md", str(card).encode()))
    result = api.create_commit(
        repo_id,
        repo_type="dataset",
        parent_commit=info.sha,
        operations=ops,
        commit_message=f"Record {name} ({count} episodes)",
    )
    print(f"[hub] 업로드 완료 {repo_id}/{prefix} ({result.oid[:10]})")
    return result.oid


def _verify(folder: Path) -> None:
    manifest = json.loads(_file(folder, MANIFEST).read_text())
    files = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    if files != set(manifest["sha256"]) | {MANIFEST} or "meta/info.json" not in files:
        raise ValueError(f"Unexpected or missing files in {folder.name}")
    for name, digest in manifest["sha256"].items():
        with _file(folder, name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError(f"Checksum mismatch: {folder.name}/{name}")


def download_sessions(repo_id: str, output: Path, session: str | None = None) -> list[Path]:
    """Fetch one pinned revision. Publish only verified sessions, without overwriting local work."""
    api = HfApi()
    info = api.repo_info(repo_id, repo_type="dataset")
    if not info.sha or info.siblings is None:
        raise ValueError("Cannot verify remote dataset revision and files")
    names = set()
    for item in info.siblings:
        match = re.fullmatch(r"sessions/([^/]+)/session\.json", item.rfilename)
        if match:
            names.add(_name(match[1]))
    if session is not None:
        names &= {_name(session)}
    if not names:
        raise FileNotFoundError("HF에 해당 세션이 없다. sessions/<이름>/session.json을 확인한다.")
    output = Path(output).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    folders = []
    for name in sorted(names):
        dest = output / name
        prefix = f"sessions/{name}/"
        if dest.exists() or dest.is_symlink():
            remote = _existing(api, repo_id, info.sha, prefix + MANIFEST)
            if (
                dest.is_symlink()
                or not (dest / MANIFEST).is_file()
                or (dest / MANIFEST).read_bytes() != remote.read_bytes()
            ):
                raise FileExistsError(f"{dest} already exists. Use a new --output directory.")
            _verify(dest)
        else:
            with TemporaryDirectory(dir=output, prefix=".downloading-") as tmp:
                api.snapshot_download(
                    repo_id,
                    repo_type="dataset",
                    revision=info.sha,
                    allow_patterns=[prefix + "*"],
                    local_dir=tmp,
                )
                folder = Path(tmp) / prefix
                _verify(folder)
                folder.rename(dest)
        folders.append(dest)
        print(f"[hub] 다운로드 확인 {dest} ({info.sha[:10]})")
    return folders


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="action", required=True)
    upload = sub.add_parser("upload", help="Upload a finished session or retry an interrupted upload")
    download = sub.add_parser("download", help="Download all sessions or just --session NAME")
    for command in (upload, download):
        command.add_argument("--repo-id", required=True)
        command.add_argument("--session", help="Session folder name without sessions/")
    upload.add_argument("--source", type=Path, required=True)
    upload.add_argument("--meta-dir", type=Path)
    upload.add_argument("--public", action="store_true", help="Allow upload to a public dataset")
    download.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "upload":
        upload_session(
            args.source, args.repo_id, meta_dir=args.meta_dir, session=args.session, private=not args.public
        )
    else:
        download_sessions(args.repo_id, args.output, args.session)


if __name__ == "__main__":
    main()
