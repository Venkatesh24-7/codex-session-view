from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from .paths import Paths

TRACK_COMMAND = "$codex-session-view"
NON_METADATA_FIELDS = {
    "messages",
    "tools",
    "git",
    "changed_files",
    "commands",
    "tests",
    "latest_response",
    "transcript_path",
    "token_usage",
    "last_error",
}


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def safe_id(value: str) -> str:
    cleaned = "".join(ch for ch in str(value) if ch.isalnum() or ch in "-_")
    if not cleaned or cleaned != str(value):
        raise ValueError("Thread id contains unsupported characters")
    return cleaned


def state_path(paths: Paths, thread_id: str) -> Path:
    return paths.tracked / f"{safe_id(thread_id)}.json"


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def load_state(paths: Paths, thread_id: str) -> dict[str, Any]:
    paths.ensure_data_dirs()
    path = state_path(paths, thread_id)
    return read_json(path) if path.is_file() else {}


def atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def normalize_state(thread_id: str, state: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(state)
    for field in NON_METADATA_FIELDS:
        normalized.pop(field, None)
    normalized["schema_version"] = 1
    normalized["thread_id"] = thread_id
    normalized.pop("session_id", None)
    if not normalized.get("activation_turn_id") and normalized.get("tracking_turn_id"):
        normalized["activation_turn_id"] = normalized["tracking_turn_id"]
    normalized.pop("tracking_turn_id", None)
    normalized["updated_at"] = now_iso()
    return normalized


def save_state(paths: Paths, thread_id: str, state: dict[str, Any]) -> None:
    paths.ensure_data_dirs()
    atomic_write_json(state_path(paths, thread_id), normalize_state(thread_id, state))


def delete_state(paths: Paths, thread_id: str) -> bool:
    path = state_path(paths, thread_id)
    paths.assert_safe_data_path(path)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def is_tracked(state: dict[str, Any]) -> bool:
    return state.get("tracking_explicit") is True


def is_tracking_prompt(prompt: str | None) -> bool:
    text = str(prompt or "").strip()
    return text == TRACK_COMMAND or text.startswith(TRACK_COMMAND + " ")


def activation_turn_id(state: dict[str, Any]) -> str | None:
    value = state.get("activation_turn_id") or state.get("tracking_turn_id")
    return str(value) if value else None


def saved_rows(paths: Paths) -> list[dict[str, Any]]:
    paths.ensure_data_dirs()
    rows: list[dict[str, Any]] = []
    for path in paths.tracked.glob("*.json"):
        state = read_json(path)
        if not is_tracked(state):
            continue
        summary = state.get("summary") if isinstance(state.get("summary"), dict) else {}
        rows.append({
            "thread_id": state.get("thread_id") or path.stem,
            "repo_name": state.get("repo_name"),
            "cwd": state.get("cwd"),
            "goal": summary.get("goal"),
            "summary_updated_at": summary.get("updated_at"),
            "status": state.get("status", "idle"),
            "updated_at": state.get("updated_at"),
        })
    rows.sort(key=lambda row: str(row.get("updated_at") or ""), reverse=True)
    return rows


def base_metadata(payload: dict[str, Any], state: dict[str, Any] | None = None) -> dict[str, Any]:
    result = dict(state or {})
    cwd = str(payload.get("cwd") or result.get("cwd") or "")
    if cwd:
        result["cwd"] = cwd
        result["repo_name"] = Path(cwd).name or cwd
    if payload.get("model"):
        result["source_model"] = payload["model"]
    return result
