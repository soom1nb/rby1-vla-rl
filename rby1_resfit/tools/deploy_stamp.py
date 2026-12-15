"""Record the deployed commit for a machine without git (UPC fallback for the stage key, ADR-045).

[개발PC] cd ~/rby1-vla-rl: python -m rby1_resfit.tools.deploy_stamp
Then copy the checkout with deploy_stamp.json to the UPC. Without git, robot_run reads the
stamp and hashes the files again (rby1_resfit, the RB-Y1 plugins and LeRobot sources, configs
excluded): unchanged files give the commit, any change gives commit+hash.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STAMP = REPO / "deploy_stamp.json"
PACKAGES = ("rby1_resfit", "rby1-lerobot", "third_party/lerobot/src")
CONFIGS = ":!rby1_resfit/configs/*.yaml"  # configs have their own digests in the stage key


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(repo: Path = REPO, output: Path | None = None) -> dict:
    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout

    if git("status", "--porcelain", "--untracked-files=all", "--", *PACKAGES, CONFIGS).strip():
        raise SystemExit(f"[stamp] {', '.join(PACKAGES)}에 커밋하지 않은 변경이 있다. 커밋한 뒤 다시 만든다")
    files = {name: _sha256(repo / name) for name in filter(None, git("ls-files", "-z", "--", *PACKAGES, CONFIGS).split("\0"))}
    stamp = {"commit": git("rev-parse", "HEAD").strip(), "files": files}
    path = output or repo / STAMP.name
    path.write_text(json.dumps(stamp, indent=1, sort_keys=True) + "\n")
    return stamp


def stamped_version(repo: Path = REPO) -> str:
    """The stamp's commit if every stamped file is unchanged and no other .py file was added."""
    try:
        stamp = json.loads((repo / STAMP.name).read_text())
        commit, files = stamp["commit"], stamp["files"]
        if not isinstance(commit, str) or not commit or not isinstance(files, dict) or not files:
            return "unknown"
        current = {}
        for name in files:
            path = repo / name
            current[name] = _sha256(path) if path.is_file() else None
        for package in PACKAGES:
            for path in (repo / package).rglob("*.py"):
                name = path.relative_to(repo).as_posix()
                if name not in files and "__pycache__" not in path.parts:
                    current[name] = _sha256(path)
    except (OSError, ValueError, KeyError, TypeError):
        return "unknown"
    if current == files:
        return commit
    changes = json.dumps(sorted(current.items()), sort_keys=True)
    return f"{commit}+{hashlib.sha256(changes.encode()).hexdigest()[:12]}"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    stamp = write(output=args.output)
    print(f"[stamp] {stamp['commit']} ({len(stamp['files'])} files) → {args.output or STAMP}")


if __name__ == "__main__":
    main()
