#!/usr/bin/env bash
set -euo pipefail

app_root="$HOME/.local/share/codex-session-view/current/app"
if [[ ! -d "$app_root" ]]; then
  printf '%s\n' "Codex Session View is not installed."
  exit 0
fi
export PYTHONPATH="$app_root${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m codex_session_view.installation uninstall
