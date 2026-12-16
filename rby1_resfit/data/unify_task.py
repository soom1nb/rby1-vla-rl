"""Optional v3 copy with one task prompt for older consumers (ADR-047).

python -m rby1_resfit.data.unify_task --source DIR [--meta-dir DIR] --output NEW

The current v2.1 converter directly accepts QA-approved mixed-prompt recordings.
Nothing under --source or --meta-dir changes. NEW holds hard links (copies across file systems)
and NEW/resfit_meta holds copies, except for the prompt fields: meta/tasks.parquet, info.json total_tasks, the
episodes' tasks, every frame's task_index, and the sidecar task of each episode recorded with a
legacy prompt and task_order final. Other sidecars keep their prompt, so QA still excludes them.
Then run QA and the converter on NEW as usual.

--confirm-current-task is only for a reviewed batch where every demonstration
already follows the current motion. Never infer that from the old text alone.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .qa_episodes import _load_v3, task_prompts
from .session_paths import RESFIT_META, session_meta_dir


def _link(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _replace_column(path: Path, name: str, value) -> None:
    table = pq.read_table(path)
    i = table.schema.get_field_index(name)
    if i < 0:
        raise KeyError(f"{path}: no {name} column")
    field = table.schema.field(i)
    table = table.set_column(i, field, pa.array([value] * len(table), type=field.type))
    path.unlink()  # a hard link: writing through it would change the source
    pq.write_table(table, path)


def _write(path: Path, text: str) -> None:
    path.unlink()
    path.write_text(text)


def unify(source: Path, output: Path, meta_dir: Path | None = None, *, confirm_current_task: bool = False) -> dict:
    import pandas as pd

    source = Path(source).expanduser().resolve(strict=True)
    folder = session_meta_dir(source, meta_dir).resolve(strict=True)
    output = Path(output).expanduser().resolve()
    side = output / RESFIT_META
    if output.exists():
        raise FileExistsError(output)
    if any(output.is_relative_to(q) for q in (source, folder)):
        raise ValueError("output must be outside the source and its metadata")
    final, legacy = task_prompts()
    info, records = _load_v3(source)
    unified = {}
    for rec in records:
        name = f"episodes/episode_{rec['episode_index']:06d}.json"
        try:
            meta = json.loads((folder / name).read_text())
            task = meta["task"]
        except (OSError, ValueError, KeyError, TypeError):
            if confirm_current_task:
                raise
            continue  # QA excludes it in the copy too
        if rec["tasks"] != [task]:
            raise ValueError(f"episode {rec['episode_index']}: dataset and sidecar prompts differ")
        if confirm_current_task and (
            meta.get("task_order") not in (None, "final")
            or meta.get("insert_hand", "left") != "left"
            or task not in legacy | {final}
        ):
            raise ValueError(f"episode {rec['episode_index']}: incompatible task or motion order")
        if task in legacy and task != final and (confirm_current_task or meta.get("task_order") == "final"):
            unified[name] = dict(meta, task=final, original_task=meta.get("original_task", task), task_order="final")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".unifying-") as tmp:
        root = Path(tmp) / "root"
        meta_copy = root / RESFIT_META
        shutil.copytree(source, root, copy_function=_link, ignore=shutil.ignore_patterns(RESFIT_META))
        shutil.copytree(folder, meta_copy)  # real copies: later sidecar edits never reach the source
        # The old archive/root checksums describe the source, not the new task metadata.
        # hub_sessions.upload_session generates a fresh manifest when publishing.
        for manifest in (root / "session.json", meta_copy / "session.json"):
            manifest.unlink(missing_ok=True)
        (root / "meta/tasks.parquet").unlink(missing_ok=True)
        pd.DataFrame({"task_index": [0]}, index=pd.Index([final], name="task")).to_parquet(root / "meta/tasks.parquet")
        _write(root / "meta/info.json", json.dumps(dict(info, total_tasks=1), indent=4) + "\n")
        for path in sorted((root / "meta/episodes").glob("chunk-*/file-*.parquet")):
            _replace_column(path, "tasks", [final])
        for path in sorted((root / "data").glob("chunk-*/file-*.parquet")):
            if any(index != 0 for index in pq.read_table(path, columns=["task_index"])["task_index"].to_pylist()):
                _replace_column(path, "task_index", 0)
        for name, meta in unified.items():
            _write(meta_copy / name, json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        root.rename(output)
    tasks = sorted({rec["tasks"][0] for rec in records if rec["tasks"]})
    return {"output": str(output), "meta_dir": str(side), "source_tasks": tasks, "unified_sidecars": sorted(unified)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--meta-dir", type=Path)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--confirm-current-task", action="store_true",
                    help="Confirm every episode uses left-hand insertion with the right wrist camera observing it.")
    args = ap.parse_args()
    result = unify(args.source, args.output, args.meta_dir, confirm_current_task=args.confirm_current_task)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
