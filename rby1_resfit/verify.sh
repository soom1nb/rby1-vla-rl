#!/usr/bin/env bash
# Run offline checks against the plugins in this checkout, even if a different
# editable installation of the same plugin exists in the current environment.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD:$PWD/third_party/lerobot/src:$PWD/rby1-lerobot/lerobot-robot-rby1:$PWD/rby1-lerobot/lerobot-teleoperator-rby1:$PWD/rby1-lerobot/lerobot-async-rby1"
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
work=$(mktemp -d)
export HF_HOME="$work/hf" XDG_CACHE_HOME="$work/cache"
echo "Test output $work"
python -m unittest discover -s rby1_resfit/tests -v
python -m rby1_resfit.executor.run smoke --output "$work/smoke"
# Completion criteria 1-10 (mock, no robot): docs/merge/verify_result.md
python -m rby1_resfit.e2e all --work "$work/e2e" --report docs/merge/verify_result.md
