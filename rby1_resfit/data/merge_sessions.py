"""Merge recording sessions into one v3 dataset with resfit_meta/ inside, so QA, unify_task, the converter and
precompute run once over every session (docs/05 §6).

python -m rby1_resfit.data.merge_sessions --sources DIR [DIR ...] --output NEW [--repo-id local/rby1_connector_pilot]
    [--push_to_hub OWNER/NAME]

For different recording IDs, explicitly select a single pilot or production split.
Only combine sessions recorded on the same setup for the same purpose.

Accept both DIR/resfit_meta and older DIR_resfit_meta directories.
The v3 data goes through LeRobot's own merge (lerobot.datasets.dataset_tools.merge_datasets, the function behind
`lerobot-edit-dataset --operation.type merge`, lerobot/scripts/lerobot_edit_dataset.py:487-529), which numbers
episodes in --sources order. NEW/resfit_meta holds copies of the sidecars renumbered the same way: episode_index,
torque_file and dataset_root (folder name) follow NEW, and source_dataset_root/source_episode_index keep the
recording. A missing sidecar stays missing, so QA still excludes that episode. Nothing under --sources changes.
--push_to_hub uploads NEW like `lerobot-edit-dataset ... --push_to_hub true` (LeRobotDataset.push_to_hub), with
resfit_meta/ inside. Sessions on the Hub are downloaded first, e.g. `hf download OWNER/NAME --repo-type dataset
--local-dir DIR`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path

from .qa_episodes import CONNECTOR_REPOS, _load_v3, recording_repo
from .session_paths import RESFIT_META, session_meta_dir


def merge(sources: list[Path], output: Path, *, repo_id: str | None = None) -> dict:
    from lerobot.datasets.dataset_tools import merge_datasets
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    sources = [Path(s).expanduser().resolve(strict=True) for s in sources]
    output = Path(output).expanduser()
    if output.is_symlink():
        raise FileExistsError(output)
    output = output.resolve()
    side = output / RESFIT_META
    folders = [session_meta_dir(s) for s in sources]
    if len(set(sources)) != len(sources):
        raise ValueError("a session is listed twice")
    if output.exists():
        raise FileExistsError(output)
    if any(output.is_relative_to(q) for q in (*sources, *folders)):
        raise ValueError("output must be outside the sessions and their metadata")
    sessions, source_ids = [], {}
    for source, folder in zip(sources, folders, strict=True):
        _, records = _load_v3(source)
        metas = {}
        for rec in records:
            path = folder / f"episodes/episode_{rec['episode_index']:06d}.json"
            if path.is_file():
                i = rec["episode_index"]
                meta = json.loads(path.read_text())
                if meta["episode_index"] != i or meta["torque_file"] != f"torque/episode_{i:06d}.npz":
                    raise ValueError(f"mismatched sidecar before renumbering: {path}")
                metas[i] = meta
        if metas:
            source_ids[source] = recording_repo({m.get("repo_id") for m in metas.values()})
        sessions.append((source, folder, records, metas))
    repo_id = recording_repo(set(source_ids.values()), repo_id)
    datasets = [LeRobotDataset(source_ids.get(s, repo_id), root=s) for s in sources]
    expected = [(rec["length"], rec["tasks"]) for _, _, records, _ in sessions for rec in records]
    report, new = [], 0
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".merging-") as tmp:
        data = Path(tmp) / "data"
        merge_datasets(datasets, output_repo_id=repo_id, output_dir=data)
        _, merged = _load_v3(data)
        if [(rec["length"], rec["tasks"]) for rec in merged] != expected:
            raise ValueError("merged episodes do not follow the session order")
        meta_copy = data / RESFIT_META
        (meta_copy / "episodes").mkdir(parents=True)
        (meta_copy / "torque").mkdir()
        for source, folder, records, metas in sessions:
            first, missing = new, []
            for rec in records:
                old = rec["episode_index"]
                torque = folder / f"torque/episode_{old:06d}.npz"
                if old not in metas or not torque.is_file():
                    missing.append(old)
                if torque.is_file():
                    shutil.copy2(torque, meta_copy / f"torque/episode_{new:06d}.npz")
                if old in metas:
                    meta = dict(metas[old], episode_index=new, torque_file=f"torque/episode_{new:06d}.npz")
                    # Folder names only: resfit_meta/ is uploaded with the dataset.
                    meta["source_dataset_root"] = Path(
                        meta.get("source_dataset_root") or meta.get("dataset_root") or source
                    ).resolve().name
                    meta.setdefault("source_episode_index", old)
                    meta.setdefault("source_repo_id", meta["repo_id"])
                    meta["repo_id"] = repo_id
                    meta["dataset_root"] = output.resolve().name
                    text = json.dumps(meta, indent=2, ensure_ascii=False) + "\n"
                    (meta_copy / f"episodes/episode_{new:06d}.json").write_text(text)
                new += 1
            report.append({"source": str(source), "episodes": [first, new - 1], "missing_sidecars": missing})
        data.rename(output)
    return {"output": str(output), "meta_dir": str(side), "repo_id": repo_id, "total_episodes": new, "sessions": report}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", type=Path, nargs="+", required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--repo-id", "--dataset.repo_id", dest="repo_id", choices=CONNECTOR_REPOS)
    ap.add_argument("--push_to_hub", metavar="OWNER/NAME", help="Upload the merged dataset with LeRobot's push_to_hub")
    args = ap.parse_args()
    if args.push_to_hub and not re.fullmatch(r"[\w.-]+/[\w.-]+", args.push_to_hub):
        ap.error("--push_to_hub takes the Hub dataset ID, OWNER/NAME")
    result = merge(args.sources, args.output, repo_id=args.repo_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.push_to_hub:
        from lerobot.datasets.lerobot_dataset import LeRobotDataset

        # As lerobot_edit_dataset.handle_merge: the Hub ID only names the upload destination.
        LeRobotDataset(args.push_to_hub, root=result["output"]).push_to_hub()
        print(f"[merge] https://huggingface.co/datasets/{args.push_to_hub}")


if __name__ == "__main__":
    main()
