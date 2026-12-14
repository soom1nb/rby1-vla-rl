"""[UPC] Files to and from the learner run folder: rsync over ssh, or a local folder in mock.

`remote` is `user@host:/abs/path` (rsync) or a local directory. rsync writes to
a hidden temporary name and renames, so the learner never reads half a file.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile


class Exchange:
    def __init__(self, remote: str, cache: Path, *, run=subprocess.run):
        self.remote, self.cache, self._run = str(remote), Path(cache), run
        self.ssh = ":" in self.remote and not Path(self.remote).exists()
        (self.cache / "actor").mkdir(parents=True, exist_ok=True)

    def _copy(self, source: str, target: Path) -> None:
        if self.ssh:
            self._run(["rsync", "-a", "--timeout=10", source, str(target)], check=True, capture_output=True)
            return
        target = target / Path(source).name if target.is_dir() else target
        with NamedTemporaryFile(dir=target.parent, delete=False, suffix=".tmp") as tmp:
            shutil.copyfile(source, tmp.name)
        os.replace(tmp.name, target)

    def push(self, path: Path, folder: str = "") -> None:
        """Copy one finished file into <remote>/<folder>/."""
        if self.ssh:
            dest = f"{self.remote.rstrip('/')}/{folder}/" if folder else f"{self.remote.rstrip('/')}/"
            self._run(["rsync", "-a", "--timeout=10", str(path), dest], check=True, capture_output=True)
            return
        target = Path(self.remote) / folder
        target.mkdir(parents=True, exist_ok=True)
        self._copy(str(path), target / Path(path).name)

    def sync(self, folder: Path, name: str) -> None:
        """Copy every finished file in `folder` that <remote>/<name>/ lacks. Safe to repeat."""
        if self.ssh:
            dest = f"{self.remote.rstrip('/')}/{name}/"
            self._run(
                ["rsync", "-a", "--ignore-existing", "--timeout=10", "--include=*.npz", "--exclude=*",
                 f"{folder}/", dest],
                check=True,
                capture_output=True,
            )
            return
        target = Path(self.remote) / name
        target.mkdir(parents=True, exist_ok=True)
        for path in sorted(Path(folder).glob("*.npz")):
            if not (target / path.name).exists():
                self._copy(str(path), target / path.name)

    def latest(self) -> tuple[dict, Path]:
        """Newest published snapshot and its local copy."""
        src = f"{self.remote.rstrip('/')}/actor/" if self.ssh else str(Path(self.remote) / "actor")
        meta_file = self.cache / "actor/latest.json"
        self._copy(src + "latest.json" if self.ssh else str(Path(src) / "latest.json"), meta_file)
        meta = json.loads(meta_file.read_text())
        local = self.cache / "actor" / meta["file"]
        if not local.exists():
            self._copy(src + meta["file"] if self.ssh else str(Path(src) / meta["file"]), local)
        return meta, local
