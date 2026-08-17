#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))

from codex_session_view.release import build_release  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=REPO / "release" / "out")
    args = parser.parse_args()
    artifact, sums = build_release(REPO, args.output)
    print(artifact)
    print(sums)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
