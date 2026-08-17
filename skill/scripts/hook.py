#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path


APP_ROOT = Path.home() / ".local" / "share" / "codex-session-view" / "current" / "app"
if not APP_ROOT.is_dir():
    raise SystemExit(0)
sys.path.insert(0, str(APP_ROOT))

from codex_session_view.hook import main  # noqa: E402

raise SystemExit(main())
