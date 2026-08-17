from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
import webbrowser
from typing import Any

from .app_server import AppServerClient, resolve_thread_id, summarize_thread
from .errors import NotTrackedError, SessionViewError, SummaryError
from .logging_utils import configure_logging, log_exception
from .metadata import activation_turn_id, is_tracked, load_state, save_state
from .paths import DEFAULT_PORT, Paths


def configured_port() -> int:
    return int(os.environ.get("CODEX_SESSION_VIEW_PORT", DEFAULT_PORT))


def notify(event: str, thread_id: str, **extra: Any) -> None:
    payload = json.dumps({"type": event, "thread_id": thread_id, **extra}).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{configured_port()}/api/notify",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(request, timeout=0.5).read()
    except Exception:
        pass


def server_healthy() -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{configured_port()}/api/health", timeout=0.4
        ) as response:
            return response.status == 200
    except Exception:
        return False


def ensure_server() -> None:
    if server_healthy():
        return
    subprocess.run(
        [sys.executable, "-m", "codex_session_view.cli", "start", "--port", str(configured_port())],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=12,
        check=True,
    )


def update_summary(paths: Paths, thread_id: str) -> None:
    state = load_state(paths, thread_id)
    if not is_tracked(state):
        raise NotTrackedError()
    state["summary_status"] = "running"
    state["last_error_code"] = None
    save_state(paths, thread_id, state)
    notify("summary-started", thread_id)

    activation_id = activation_turn_id(state)
    resolved = str(state.get("codex_thread_id") or "")
    if not resolved:
        with AppServerClient(timeout=25) as client:
            resolved = resolve_thread_id(client, thread_id, activation_id)
        state = load_state(paths, thread_id)
        state["codex_thread_id"] = resolved
        save_state(paths, thread_id, state)
    excluded = {activation_id} if activation_id else set()
    summary, conversation = summarize_thread(resolved, excluded)

    state = load_state(paths, thread_id)
    state["summary"] = summary
    state["summary_status"] = "ready"
    state["last_error_code"] = None
    state["last_known_turn_count"] = conversation.turn_count
    save_state(paths, thread_id, state)
    notify("summary-updated", thread_id, turn_count=conversation.turn_count)


def record_summary_error(paths: Paths, thread_id: str, exc: BaseException) -> None:
    state = load_state(paths, thread_id)
    if not is_tracked(state):
        return
    state["summary_status"] = "error"
    state["last_error_code"] = exc.code if isinstance(exc, SessionViewError) else SummaryError.code
    save_state(paths, thread_id, state)
    notify("summary-error", thread_id, error_code=state["last_error_code"])


def activate(paths: Paths, thread_id: str) -> int:
    logger = configure_logging(paths, "codex_session_view.worker")
    state = load_state(paths, thread_id)
    if not is_tracked(state):
        return 2
    try:
        update_summary(paths, thread_id)
    except Exception as exc:
        record_summary_error(paths, thread_id, exc)
        log_exception(logger, "initial-summary-failed", thread_id, exc)
    ensure_server()
    url = f"http://127.0.0.1:{configured_port()}/session/{thread_id}"
    webbrowser.open_new_tab(url)
    notify("tracking-opened", thread_id)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="codex-session-view-worker")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("activate", "summary"):
        item = commands.add_parser(command)
        item.add_argument("--thread-id", required=True)
    item = commands.add_parser("notify")
    item.add_argument("--thread-id", required=True)
    item.add_argument("--event", required=True)
    args = parser.parse_args()
    paths = Paths.discover()
    logger = configure_logging(paths, "codex_session_view.worker")

    if args.command == "activate":
        return activate(paths, args.thread_id)
    if args.command == "notify":
        notify(args.event, args.thread_id)
        return 0
    try:
        update_summary(paths, args.thread_id)
        return 0
    except Exception as exc:
        record_summary_error(paths, args.thread_id, exc)
        log_exception(logger, "summary-failed", args.thread_id, exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
