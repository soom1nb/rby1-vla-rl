#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
source ./env.sh
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
python - <<'PY'
import importlib.util
from pathlib import Path
root = Path.cwd()
for package in ("rby1_resfit", "lerobot", "lerobot_robot_rby1", "lerobot_teleoperator_rby1", "lerobot_async_inference"):
    spec = importlib.util.find_spec(package)
    if not spec or not spec.origin or not Path(spec.origin).resolve().is_relative_to(root):
        raise RuntimeError(f"{package} is missing or imported from outside {root}")
    print(package, Path(spec.origin).relative_to(root))
PY
exec bash rby1_resfit/verify.sh
