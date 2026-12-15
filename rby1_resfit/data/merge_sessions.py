"""Merge recording sessions into one v3 dataset and one sidecar folder, so QA, unify_task, the converter and
precompute run once over every session (docs/05 §6).

python -m rby1_resfit.data.merge_sessions --sources DIR [DIR ...] --output NEW

record_with_stages writes each session to NAME_YYYYMMDD_HHMMSS with NAME_YYYYMMDD_HHMMSS_resfit_meta beside it.
The v3 data goes through LeRobot's own merge (lerobot.datasets.dataset_tools.merge_datasets, the function behind
`lerobot-edit-dataset --operation.type merge`, lerobot/scripts/lerobot_edit_dataset.py:487-529), which numbers
episodes in --sources order. NEW_resfit_meta holds copies of the sidecars renumbered the same way: episode_index,
torque_file and dataset_root follow NEW, and source_dataset_root/source_episode_index keep the recording. A missing
sidecar stays missing, so QA still excludes that episode. Nothing under --sources or their sidecars changes.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from .qa_episodes import _load_v3


def merge(sources: list[Path], output: Path) -> dict:
    from lerobot.datasets.dataset_tools import merge_datasets
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    sources = [Path(s).expanduser().resolve(strict=True) for s in sources]
    output = Path(output).expanduser().resolve()
    side = output.with_name(output.name + "_resfit_meta")
    folders = [s.with_name(s.name + "_resfit_meta") for s in sources]
    if len(set(sources)) != len(sources):
        raise ValueError("a session is listed twice")
    if output.exists() or side.exists():
        raise FileExistsError(output if output.exists() else side)
    if any(p.is_relative_to(q) for p in (output, side) for q in (*sources, *folders)):
        raise ValueError("output must be outside the sessions and their metadata")
    sessions, repo_ids = [], set()
    for source, folder in zip(sources, folders, strict=True):
        _, records = _load_v3(source)
        metas = {}
        for rec in records:
            path = folder / f"episodes/episode_{rec['episode_index']:06d}.json"
            if path.is_file():
                metas[rec["episode_index"]] = json.loads(path.read_text())
                repo_ids.add(metas[rec["episode_index"]]["repo_id"])
        sessions.append((source, folder, records, metas))
    if len(repo_ids) != 1:
        raise ValueError(f"expected one recording repo_id, got {sorted(repo_ids)}")
    repo_id = repo_ids.pop()

    merge_datasets([LeRobotDataset(repo_id, root=s) for s in sources], output_repo_id=repo_id, output_dir=output)
    _, merged = _load_v3(output)
    expected = [(rec["length"], rec["tasks"]) for _, _, records, _ in sessions for rec in records]
    if [(rec["length"], rec["tasks"]) for rec in merged] != expected:
        raise ValueError("merged episodes do not follow the session order")

    report, new = [], 0
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".merging-") as tmp:
        meta_copy = Path(tmp) / "meta"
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
                    meta.setdefault("source_dataset_root", meta.get("dataset_root", str(source)))
                    meta.setdefault("source_episode_index", old)
                    meta["dataset_root"] = str(output)
                    text = json.dumps(meta, indent=2, ensure_ascii=False) + "\n"
                    (meta_copy / f"episodes/episode_{new:06d}.json").write_text(text)
                new += 1
            report.append({"source": str(source), "episodes": [first, new - 1], "missing_sidecars": missing})
        meta_copy.rename(side)
    return {"output": str(output), "meta_dir": str(side), "repo_id": repo_id, "total_episodes": new, "sessions": report}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", type=Path, nargs="+", required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(merge(args.sources, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
