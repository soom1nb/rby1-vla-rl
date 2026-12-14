#!/usr/bin/env bash
# Source from Bash for the recording / ResFiT environment only.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    echo 'Use: source ./env.sh' >&2
    exit 2
fi
_rb_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
_rb_venv="$_rb_root/.venv"
if [[ ! -f "$_rb_venv/bin/activate" && -e "$_rb_root/.git" ]]; then
    _rb_venv="$(git -C "$_rb_root" config --local --get rby1.venv 2>/dev/null || true)"
fi
if [[ -n "$_rb_venv" && -f "$_rb_venv/bin/activate" ]]; then
    source "$_rb_venv/bin/activate"
fi
export PYTHONPATH="$_rb_root:$_rb_root/third_party/lerobot/src:$_rb_root/rby1-lerobot/lerobot-robot-rby1:$_rb_root/rby1-lerobot/lerobot-teleoperator-rby1:$_rb_root/rby1-lerobot/lerobot-async-rby1"
unset _rb_root _rb_venv
