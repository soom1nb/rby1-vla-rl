"""Publish a standard LeRobot v3 dataset or work with older sessions/ archives.

python -m rby1_resfit.data.hub_sessions upload --repo-id ORG/NAME --source SESSION [--layout sessions]
python -m rby1_resfit.data.hub_sessions upload --owner USERNAME --source SESSION --public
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
from huggingface_hub.utils import validate_repo_id

from .session_paths import RESFIT_META, session_meta_dir

MANIFEST = "session.json"
ROOT_MANIFEST = f"{RESFIT_META}/{MANIFEST}"
ROOT_DIRS = ("data", "meta", "videos", RESFIT_META)
VERSION = "v3.0"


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
    if info["codebase_version"] != VERSION or type(count) is not int or count < 1:
        raise ValueError("Expected a finalized non-empty LeRobot v3 recording")
    tasks = pq.read_table(files["meta/tasks.parquet"]).to_pandas()
    prompts = set(tasks["task"] if "task" in tasks.columns else tasks.index)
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
            if meta["task"] not in prompts or (meta["episode_index"], meta["num_frames"], meta["fps"], [meta["task"]]) != (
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


def _check_append(old: dict, new: dict, remote_files: set[str], manifest_key: str = MANIFEST) -> None:
    """A resume may extend its own recording, but cannot replace earlier sidecars."""
    prior = old["sha256"]
    if (
        not prior
        or remote_files != set(prior) | {manifest_key}
        or old.get("session") != new.get("session")
        or old["episodes"] >= new["episodes"]
        or not prior.keys() <= new["sha256"].keys()
        or any(new["sha256"][k] != v for k, v in prior.items() if k.startswith(f"{RESFIT_META}/"))
    ):
        raise FileExistsError("HF recording conflict. Use a new dataset ID or a separate archive session.")


def _tag_version(api: HfApi, repo_id: str, revision: str, parent: str) -> None:
    """LeRobot resolves v3.0 before it looks for meta/info.json."""
    refs = api.list_repo_refs(repo_id, repo_type="dataset")
    tag = next((t for t in refs.tags if t.name == VERSION), None)
    if tag is not None:
        if tag.target_commit == revision:
            return
        if tag.target_commit != parent or parent == revision:
            raise RuntimeError(f"{repo_id}: {VERSION} tag changed independently. Check the Hub revisions.")
        api.delete_tag(repo_id, repo_type="dataset", tag=VERSION)
    api.create_tag(repo_id, repo_type="dataset", tag=VERSION, revision=revision)


def visualizer_url(repo_id: str) -> str:
    """Point the LeRobot Space at the published repository, not the recording ID."""
    return f"https://huggingface.co/spaces/lerobot/visualize_dataset?path=/{repo_id}/episode_0"


def _verify_root_upload(api: HfApi, repo_id: str, revision: str, hashes: dict[str, str]) -> None:
    """Check the committed tree and large-file digests without re-downloading videos."""
    info = api.repo_info(repo_id, repo_type="dataset", revision=revision, files_metadata=True)
    if info.sha != revision or info.siblings is None:
        raise RuntimeError("Could not verify the committed HF dataset")
    files = {f.rfilename: f for f in info.siblings}
    missing = (set(hashes) | {ROOT_MANIFEST, "README.md"}) - files.keys()
    if missing:
        raise RuntimeError(f"Missing files on HF: {sorted(missing)}")
    for path, digest in hashes.items():
        lfs = files[path].lfs
        if lfs is not None and lfs.sha256 != digest:
            raise RuntimeError(f"Remote checksum mismatch: {path}")
    visibility = "비공개" if info.private else "공개"
    print(f"[hub] {visibility} 데이터셋 확인 https://huggingface.co/datasets/{repo_id}")
    print(f"[hub] Visualize Dataset {visualizer_url(repo_id)}")


def _card(api: HfApi, repo_id: str, revision: str, paths: set[str], tags: list[str], root: bool) -> bytes:
    if "README.md" in paths:
        card = DatasetCard(_existing(api, repo_id, revision, "README.md").read_text())
    else:
        card = DatasetCard("---\ntags: []\n---\n# " + repo_id + "\n")
    if root:
        # Match LeRobot's data_files selection so the viewer won't mix the frame,
        # task and episode parquet schemas or try to treat sidecars as samples.
        card.data.configs = [{"config_name": "default", "data_files": "data/*/*.parquet"}]
        card.data.task_categories = ["robotics"]
        tags = ["LeRobot", *tags]
        link = visualizer_url(repo_id)
        if link not in card.text:
            badge = "https://huggingface.co/datasets/huggingface/badges/resolve/main/visualize-this-dataset-xl.svg"
            card.text = card.text.rstrip() + f"\n\n[![Visualize Dataset]({badge})]({link})\n"
    card.data.tags = list(dict.fromkeys([*(getattr(card.data, "tags", None) or []), *tags]))
    return str(card).encode()


def _publish(
    api: HfApi,
    repo_id: str,
    name: str,
    count: int,
    ops: list,
    hashes: dict[str, str],
    *,
    prefix: str,
    private: bool,
    tags: list[str] | None,
) -> str:
    """Commit one recording, including the manifest and dataset card, at a pinned parent."""
    root = not prefix
    key = ROOT_MANIFEST if root else MANIFEST
    destination = repo_id if root else f"{repo_id}/{prefix}"
    print(f"[hub] {destination} 업로드 준비 ({count}개 에피소드)", flush=True)
    api.create_repo(repo_id, repo_type="dataset", private=private, exist_ok=True)
    info = api.repo_info(repo_id, repo_type="dataset")
    if private and info.private is not True:
        raise PermissionError("공개 HF 저장소다. 비공개 저장소를 지정하거나 공개 업로드를 명시한다.")
    if not info.sha or info.siblings is None:
        raise ValueError("Cannot verify remote dataset revision and files")
    paths = {item.rfilename for item in info.siblings}
    if root:
        if any(p.startswith("sessions/") for p in paths):
            raise FileExistsError("기존 sessions/ 저장소다. 새 ID를 쓰거나 --layout sessions를 지정한다.")
        previous = paths - {".gitattributes", "README.md", "LICENSE"}
    else:
        if ROOT_MANIFEST in paths or "meta/info.json" in paths:
            raise FileExistsError("LeRobot 데이터셋 최상위에 sessions/를 섞을 수 없다. 별도 저장소를 쓴다.")
        previous = {p[len(prefix):] for p in paths if p.startswith(prefix)}
    if previous:
        if key not in previous:
            raise FileExistsError(f"Untracked dataset at {destination}. Use a new dataset ID.")
        old = json.loads(_existing(api, repo_id, info.sha, prefix + key).read_text())
        tags = list(dict.fromkeys([*old.get("tags", []), *(tags or [])]))
    manifest = {"episodes": count, "sha256": hashes, "tags": tags or []}
    if root:
        manifest["session"] = name
    if previous:
        if old == manifest and previous == set(hashes) | {key}:
            if root:
                _tag_version(api, repo_id, info.sha, info.sha)
                _verify_root_upload(api, repo_id, info.sha, hashes)
            print(f"[hub] 이미 같은 세션이 있다. {destination}")
            return info.sha
        _check_append(old, manifest, previous, key)
    ops.append(CommitOperationAdd(prefix + key, _json(manifest)))
    if root or tags:
        ops.append(CommitOperationAdd("README.md", _card(api, repo_id, info.sha, paths, tags or [], root)))
    result = api.create_commit(
        repo_id,
        repo_type="dataset",
        parent_commit=info.sha,
        operations=ops,
        commit_message=f"Record {name} ({count} episodes)",
    )
    if root:
        _tag_version(api, repo_id, result.oid, info.sha)
        _verify_root_upload(api, repo_id, result.oid, hashes)
    print(f"[hub] 업로드 완료 {destination} ({result.oid[:10]})")
    return result.oid


def upload_session(
    root: Path,
    repo_id: str,
    *,
    meta_dir: Path | None = None,
    session: str | None = None,
    private: bool = True,
    tags: list[str] | None = None,
    layout: str | None = None,
) -> str:
    """Upload to the exact target ID. An explicit legacy --session selects the archive layout."""
    if layout is None:
        layout = "sessions" if session is not None else "root"
    if layout not in ("root", "sessions") or (session is not None and layout == "root"):
        raise ValueError("--session names an archive entry. Use --layout sessions or omit --session.")
    validate_repo_id(repo_id)
    if repo_id.count("/") != 1:
        raise ValueError("Provide the HF owner and dataset name as owner/name")
    root = Path(root).expanduser().resolve(strict=True)
    name = _name(root.name if session is None else session)
    prefix = f"sessions/{name}/" if layout == "sessions" else ""
    count, files = _payload(root, meta_dir)
    ops = [CommitOperationAdd(prefix + key, src) for key, src in files.items()]
    hashes = {key: op.upload_info.sha256.hex() for key, op in zip(files, ops, strict=True)}
    return _publish(HfApi(), repo_id, name, count, ops, hashes, prefix=prefix, private=private, tags=tags)


def _verify(folder: Path, key: str = MANIFEST) -> None:
    manifest = json.loads(_file(folder, key).read_text())
    files = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    if files != set(manifest["sha256"]) | {key} or "meta/info.json" not in files:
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
    paths = {item.rfilename for item in info.siblings}
    names = {_name(m[1]) for p in paths if (m := re.fullmatch(r"sessions/([^/]+)/session\.json", p))}
    root = ROOT_MANIFEST in paths
    if root:
        if names:
            raise ValueError("Ambiguous Hub layout: both a root dataset and a sessions archive")
        manifest = json.loads(_existing(api, repo_id, info.sha, ROOT_MANIFEST).read_text())
        names.add(_name(manifest["session"]))
    if session is not None:
        names &= {_name(session)}
    if not names:
        raise FileNotFoundError("HF 세션을 찾을 수 없다. resfit_meta/session.json 또는 sessions/<이름>/session.json을 확인한다.")
    output = Path(output).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    folders = []
    for name in sorted(names):
        dest = output / name
        prefix = "" if root else f"sessions/{name}/"
        key = ROOT_MANIFEST if root else MANIFEST
        if dest.exists() or dest.is_symlink():
            remote = _existing(api, repo_id, info.sha, prefix + key)
            if (
                dest.is_symlink()
                or not (dest / key).is_file()
                or (dest / key).read_bytes() != remote.read_bytes()
            ):
                raise FileExistsError(f"{dest} already exists. Use a new --output directory.")
            _verify(dest, key)
        else:
            with TemporaryDirectory(dir=output, prefix=".downloading-") as tmp:
                api.snapshot_download(
                    repo_id,
                    repo_type="dataset",
                    revision=info.sha,
                    allow_patterns=[f"{d}/*" for d in ROOT_DIRS] if root else [prefix + "*"],
                    local_dir=tmp,
                )
                folder = Path(tmp) / prefix
                if root:
                    # Keep the Hub client's .cache directory outside the verified dataset.
                    folder = Path(tmp) / "verified"
                    folder.mkdir()
                    for d in ROOT_DIRS:
                        source = Path(tmp) / d
                        if source.is_dir():
                            source.rename(folder / d)
                _verify(folder, key)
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
    destination = upload.add_mutually_exclusive_group(required=True)
    destination.add_argument("--repo-id", help="Exact owner/name, without adding another timestamp")
    destination.add_argument("--owner", help="Use owner/<local folder name>, preserving the recording timestamp")
    download.add_argument("--repo-id", required=True)
    for command in (upload, download):
        command.add_argument("--session", help="Session folder name without sessions/")
    upload.add_argument("--layout", choices=("root", "sessions"), help="Default: root (sessions with --session)")
    upload.add_argument("--source", type=Path, required=True)
    upload.add_argument("--meta-dir", type=Path)
    upload.add_argument("--public", action="store_true", help="Allow upload to a public dataset")
    download.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "upload":
        if args.owner is not None:
            if args.session is not None or args.layout == "sessions":
                parser.error("--owner is for one dataset per folder. For archives, use --repo-id.")
            args.repo_id = f"{args.owner}/{args.source.expanduser().resolve().name}"
        upload_session(
            args.source, args.repo_id, meta_dir=args.meta_dir, session=args.session, private=not args.public,
            layout=args.layout,
        )
    else:
        download_sessions(args.repo_id, args.output, args.session)


if __name__ == "__main__":
    main()
