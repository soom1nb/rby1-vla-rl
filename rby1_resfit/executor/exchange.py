"""[UPC] Files to and from the learner run folder: rsync over ssh, or a local folder in mock.

`remote` is `user@host:/abs/path` (rsync) or a local directory. rsync writes to
a hidden temporary name and renames, so the learner never reads half a file.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

import torch

from ..rl.train import digest


class TransferError(OSError):
    """A copy did not complete or arrived changed. Safe to retry."""


RETRYABLE = (subprocess.CalledProcessError, OSError, json.JSONDecodeError)
# Fail instead of hanging on a password prompt or an unreachable host; rsync --timeout covers only I/O.
SSH = "ssh -o BatchMode=yes -o ConnectTimeout=10"


class Exchange:
    def __init__(self, remote: str, cache: Path, *, run=subprocess.run):
        self.remote, self.cache, self._run = str(remote), Path(cache), run
        self.ssh = ":" in self.remote and not Path(self.remote).exists()
        if self.ssh and not re.fullmatch(
            r"(?:[a-zA-Z0-9_][\w.-]*@)?[a-zA-Z0-9][\w.-]*:/[a-zA-Z0-9_./-]+",
            self.remote,
        ):
            raise ValueError("Expected host:/absolute/run/path")
        (self.cache / "actor").mkdir(parents=True, exist_ok=True)
        self.hashes = {}

    def _copy(self, source: str, target: Path) -> None:
        if self.ssh:
            self._run(
                [
                    "rsync",
                    "-a",
                    f"--rsh={SSH}",
                    "--ignore-times",
                    "--timeout=10",
                    "--",
                    source,
                    str(target),
                ],
                check=True,
                capture_output=True,
            )
            return
        target = target / Path(source).name if target.is_dir() else target
        with NamedTemporaryFile(dir=target.parent, delete=False, suffix=".tmp") as tmp:
            shutil.copyfile(source, tmp.name)
        os.replace(tmp.name, target)

    def push(self, path: Path, folder: str = "") -> None:
        """Copy one finished file into <remote>/<folder>/."""
        if self.ssh:
            dest = (
                f"{self.remote.rstrip('/')}/{folder}/"
                if folder
                else f"{self.remote.rstrip('/')}/"
            )
            self._run(
                [
                    "rsync",
                    "-a",
                    f"--rsh={SSH}",
                    "--ignore-times",
                    "--timeout=10",
                    "--",
                    str(path),
                    dest,
                ],
                check=True,
                capture_output=True,
            )
            return
        target = Path(self.remote) / folder
        target.mkdir(parents=True, exist_ok=True)
        self._copy(str(path), target / Path(path).name)

    def sync(self, folder: Path, name: str) -> None:
        """Copy every finished file in `folder` that <remote>/<name>/ lacks. Safe to repeat."""
        if self.ssh:
            dest = f"{self.remote.rstrip('/')}/{name}/"
            self._run(
                [
                    "rsync",
                    "-a",
                    f"--rsh={SSH}",
                    "--ignore-existing",
                    "--timeout=10",
                    "--include=*.npz",
                    "--exclude=*",
                    "--",
                    f"{folder}/",
                    dest,
                ],
                check=True,
                capture_output=True,
            )
            return
        target = Path(self.remote) / name
        target.mkdir(parents=True, exist_ok=True)
        for path in sorted(Path(folder).glob("*.npz")):
            dest = target / path.name
            if not dest.exists():
                self._copy(str(path), dest)
            elif self._digest(dest) != self._digest(path):
                raise ValueError("Conflicting online files")

    def _digest(self, path):
        info = path.stat()
        key = (path, info.st_ino, info.st_size, info.st_ctime_ns)
        if key not in self.hashes:
            self.hashes[key] = digest(path)
        return self.hashes[key]

    def latest(self) -> tuple[dict, Path]:
        """Newest published snapshot and its local copy."""
        src = (
            f"{self.remote.rstrip('/')}/actor/"
            if self.ssh
            else str(Path(self.remote) / "actor")
        )
        meta_file = self.cache / "actor/latest.json"
        self._copy(
            src + "latest.json" if self.ssh else str(Path(src) / "latest.json"),
            meta_file,
        )
        meta = json.loads(meta_file.read_text())
        n = meta["episodes"]
        if (
            type(n) is not int
            or not 0 <= n <= 999999
            or meta["file"] != f"ep{n:06d}.pt"
            or not re.fullmatch("[0-9a-f]{32}", meta["run_id"])
            or not re.fullmatch("[0-9a-f]{64}", meta["sha256"])
        ):
            raise ValueError("Malformed snapshot identity")
        folder = self.cache / "actor" / meta["run_id"]
        folder.mkdir(exist_ok=True)
        local = folder / meta["file"]
        if not local.is_file() or digest(local) != meta["sha256"]:
            remote = src + meta["file"] if self.ssh else str(Path(src) / meta["file"])
            with NamedTemporaryFile(dir=folder, delete=False) as f:
                tmp = Path(f.name)
            try:
                self._copy(remote, tmp)
                if digest(tmp) != meta["sha256"]:
                    raise TransferError("Actor digest mismatch")
                os.replace(tmp, local)
            finally:
                tmp.unlink(missing_ok=True)
        return meta, local

    def receive(self, online, anchor, *, abort=lambda: False, timeout=None, max_lag=1, say=print, retry=2.0):
        """Pin one learner run before sending anything. Verify the entire consumed prefix.

        Waits until the learner is at most max_lag episodes behind. Copy failures and a slow
        learner only wait (the arm is already stopped by cancel_control); abort() ends the wait.
        """
        if max_lag not in (0, 1):
            raise ValueError("Invalid learner lag")
        files = sorted(online.glob("*.npz"))
        if any(p.name != f"{i:06d}.npz" for i, p in enumerate(files, 1)):
            raise ValueError("Nonconsecutive online episodes")
        history = [(p.name, self._digest(p)) for p in files]
        deadline = None if timeout is None else time.monotonic() + timeout
        sent = False
        noted = 0.0
        while not abort():
            try:
                meta, path = self.latest()
            except RETRYABLE as exc:
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError("Learner snapshot unavailable") from exc
                say(f"[exchange] learner 스냅숏을 받지 못했다({type(exc).__name__}: {exc}). {retry:g} s 뒤 다시 시도")
                time.sleep(retry)
                continue
            data = torch.load(path, weights_only=True, map_location="cpu")
            n = meta["episodes"]
            if (
                n > len(files)
                or data["history"] != history[:n]
                or any(data[k] != meta[k] for k in ("run_id", "episodes", "steps"))
                or data["learner"]["updates"] != meta["updates"]
                or data["learner"]["config"] != anchor["learner"]["config"]
                or data["schedule"] != anchor["schedule"]
                or not data["learner"].get("actor_only")
                or any(
                    data[k] != anchor[k]
                    for k in (
                        "setup",
                        "task",
                        "alignment_rule",
                        "synthetic",
                        "demo_hash",
                    )
                )
            ):
                raise ValueError("Snapshot setup, history or version mismatch")
            pin = self.cache / "binding.json"
            if not pin.exists():
                with pin.open("x") as stream:
                    json.dump({"run_id": data["run_id"], "episodes": n}, stream)
            bound = json.loads(pin.read_text())
            if bound["run_id"] != data["run_id"] or n < bound["episodes"]:
                raise ValueError("Learner changed or rolled back")
            if n > bound["episodes"]:
                with NamedTemporaryFile("w", dir=pin.parent, delete=False) as stream:
                    json.dump({"run_id": data["run_id"], "episodes": n}, stream)
                os.replace(stream.name, pin)
            if not sent:
                try:
                    self.sync(online, "online")
                except RETRYABLE as exc:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise TimeoutError("Online episodes not sent") from exc
                    say(f"[exchange] 온라인 에피소드를 보내지 못했다({type(exc).__name__}). {retry:g} s 뒤 다시 시도")
                    time.sleep(retry)
                    continue
                sent = True
            if len(files) - n <= max_lag:
                return data, path
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("Learner did not reach requested episode")
            if time.monotonic() - noted >= 10:
                noted = time.monotonic()
                say(f"[exchange] learner 대기: 반영 {n}/{len(files)}. 기다리는 중(q로 종료)")
            time.sleep(0.5)
        return None

    def publish_scores(self, run, run_id):
        """Rebuild eval_scores.json from robot_run alignment evaluations of this learner run. Safe to retry."""
        scores = {}
        log = run / "cycle_log.jsonl"
        for line in log.read_text().splitlines() if log.is_file() else []:
            trial = json.loads(line)
            if (
                trial.get("learner_id") != run_id
                or trial.get("stage") != "eval"
                or trial.get("result") not in ("0", "1")
                or trial.get("mock")
                or trial.get("full_task")
            ):
                continue
            row = scores.setdefault(
                trial["snapshot"], {"success": 0, "valid": 0, "run_id": run_id}
            )
            row["valid"] += 1
            row["success"] += trial["result"] == "1"
        with NamedTemporaryFile("w", dir=run, delete=False) as file:
            json.dump(scores, file, indent=2)
        target = run / "eval_scores.json"
        os.replace(file.name, target)
        self.push(target)
