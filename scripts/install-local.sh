#!/usr/bin/env bash
set -euo pipefail

script_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
repo_root="$(CDPATH= cd -- "$script_dir/.." && pwd)"
export PYTHONPATH="$repo_root/app${PYTHONPATH:+:$PYTHONPATH}"
python3 -m codex_session_view.cli stop >/dev/null 2>&1 || true
python3 -m codex_session_view.installation install --source "$repo_root"
exec "$HOME/.local/bin/codex-session-view" start
