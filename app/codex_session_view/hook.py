from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .logging_utils import configure_logging, log_exception
from .metadata import base_metadata, is_tracked, is_tracking_prompt, load_state, now_iso, save_state
from .paths import Paths


def read_payload() -> dict[str, Any]:
    try:
        value = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        return {}
    return value if isinstance(value, dict) else {}


def _spawn_worker(paths: Paths, *arguments: str) -> None:
    paths.ensure_data_dirs()
    log = (paths.logs / "worker.log").open("ab", buffering=0)
    environment = os.environ.copy()
    app_root = str(Path(__file__).resolve().parents[1])
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        os.pathsep.join((app_root, existing_pythonpath)) if existing_pythonpath else app_root
    )
    try:
        subprocess.Popen(
            [sys.executable, "-m", "codex_session_view.worker", *arguments],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
            close_fds=True,
            env=environment,
        )
    finally:
        log.close()


def process_event(payload: dict[str, Any], paths: Paths) -> int:
    event = str(payload.get("hook_event_name") or payload.get("event") or "")
    thread_id = str(payload.get("session_id") or payload.get("thread_id") or "").strip()
    if not thread_id:
        return 0
    state = load_state(paths, thread_id)
    tracked = is_tracked(state)

    if event == "UserPromptSubmit":
        prompt = str(payload.get("prompt") or "")
        turn_id = str(payload.get("turn_id") or "")
        if is_tracking_prompt(prompt):
            state = base_metadata(payload, state)
            state.update({
                "tracking_explicit": True,
                "status": "preparing",
                "activated_at": state.get("activated_at") or now_iso(),
                "activation_turn_id": turn_id,
                "summary_status": "pending",
                "last_error_code": None,
            })
            save_state(paths, thread_id, state)
        elif tracked:
            state = base_metadata(payload, state)
            state["status"] = "running"
            save_state(paths, thread_id, state)
            _spawn_worker(paths, "notify", "--thread-id", thread_id, "--event", "turn-started")
        return 0

    if not tracked:
        return 0

    state = base_metadata(payload, state)
    if event == "Stop":
        turn_id = str(payload.get("turn_id") or "")
        state["status"] = "idle"
        save_state(paths, thread_id, state)
        if turn_id and turn_id == str(state.get("activation_turn_id") or ""):
            _spawn_worker(paths, "activate", "--thread-id", thread_id)
        else:
            _spawn_worker(paths, "notify", "--thread-id", thread_id, "--event", "turn-completed")
    elif event == "SessionEnd":
        state["status"] = "ended"
        state["ended_at"] = now_iso()
        save_state(paths, thread_id, state)
        _spawn_worker(paths, "notify", "--thread-id", thread_id, "--event", "session-ended")
    elif event == "SessionStart":
        state["status"] = "idle"
        save_state(paths, thread_id, state)
    return 0


def main() -> int:
    paths = Paths.discover()
    logger = configure_logging(paths, "codex_session_view.hook")
    try:
        return process_event(read_payload(), paths)
    except Exception as exc:
        log_exception(logger, "hook-failed", None, exc)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
