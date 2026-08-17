from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any

from .errors import AppServerError
from .version import VERSION


SCHEMA_REJECTION_MARKERS = (
    "unknown variant",
    "invalid type",
    "invalid request",
    "expected one of",
    "unknown field",
)


def is_schema_rejection(error: BaseException) -> bool:
    message = str(error).lower()
    return any(marker in message for marker in SCHEMA_REJECTION_MARKERS)


@dataclass(frozen=True)
class SandboxDialect:
    name: str
    turn_policy: dict[str, Any]
    thread_start_sandbox: str


LEGACY_SANDBOX = SandboxDialect(
    name="legacy-kebab",
    turn_policy={"type": "read-only"},
    thread_start_sandbox="read-only",
)

CURRENT_SANDBOX = SandboxDialect(
    name="current-camel",
    turn_policy={"type": "readOnly", "access": {"type": "fullAccess"}},
    thread_start_sandbox="readOnly",
)


class AppServerClient:
    """Small fail-closed JSON-RPC client for ``codex app-server`` over stdio."""

    def __init__(self, timeout: float = 20.0, binary: str | None = None):
        self.timeout = timeout
        self.binary = binary
        self.proc: subprocess.Popen[str] | None = None
        self.inbox: queue.Queue[dict[str, Any]] = queue.Queue()
        self.notifications: queue.Queue[dict[str, Any]] = queue.Queue()
        self.next_id = 1
        self.stderr_tail: list[str] = []
        self.initialize_result: dict[str, Any] = {}

    def __enter__(self) -> "AppServerClient":
        binary = self.binary or os.environ.get("CODEX_SESSION_VIEW_CODEX_BIN") or shutil.which("codex")
        if not binary:
            raise AppServerError("Could not find `codex` in PATH")
        try:
            self.proc = subprocess.Popen(
                [binary, "app-server", "--listen", "stdio://"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                close_fds=True,
            )
        except OSError as exc:
            raise AppServerError(f"Could not start Codex App Server: {exc}") from exc
        threading.Thread(target=self._read_stdout, name="csv-app-server-out", daemon=True).start()
        threading.Thread(target=self._read_stderr, name="csv-app-server-err", daemon=True).start()
        try:
            self.initialize_result = self.request(
                "initialize",
                {
                    "clientInfo": {
                        "name": "codex_session_view",
                        "title": "Codex Session View",
                        "version": VERSION,
                    },
                    "capabilities": {
                        "experimentalApi": True,
                        "optOutNotificationMethods": ["item/agentMessage/delta"],
                    },
                },
                timeout=min(15.0, self.timeout),
            )
            self.notify("initialized", {})
        except Exception:
            self.close()
            raise
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        proc = self.proc
        self.proc = None
        if not proc:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass

    def _read_stdout(self) -> None:
        proc = self.proc
        if not proc or not proc.stdout:
            return
        for raw in proc.stdout:
            try:
                value = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                self.inbox.put(value)

    def _read_stderr(self) -> None:
        proc = self.proc
        if not proc or not proc.stderr:
            return
        for raw in proc.stderr:
            line = raw.rstrip()
            if line:
                self.stderr_tail.append(line)
                self.stderr_tail[:] = self.stderr_tail[-40:]

    def _send(self, message: dict[str, Any]) -> None:
        proc = self.proc
        if not proc or not proc.stdin or proc.poll() is not None:
            detail = " | ".join(self.stderr_tail[-3:])
            raise AppServerError(f"Codex App Server stopped unexpectedly. {detail}".strip())
        try:
            proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            proc.stdin.flush()
        except OSError as exc:
            raise AppServerError(f"Could not write to Codex App Server: {exc}") from exc

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"method": method, "params": params or {}})

    def reject_interactive_request(self, message: dict[str, Any]) -> None:
        self._send({
            "id": message.get("id"),
            "error": {
                "code": -32601,
                "message": "Codex Session View does not service interactive requests",
            },
        })

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        request_id = self.next_id
        self.next_id += 1
        self._send({"method": method, "id": request_id, "params": params or {}})
        deadline = time.monotonic() + (timeout if timeout is not None else self.timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                detail = " | ".join(self.stderr_tail[-3:])
                raise AppServerError(f"Timed out waiting for {method}. {detail}".strip())
            try:
                message = self.inbox.get(timeout=remaining)
            except queue.Empty as exc:
                raise AppServerError(f"Timed out waiting for {method}") from exc
            if message.get("id") == request_id and ("result" in message or "error" in message):
                if "error" in message:
                    error = message.get("error")
                    detail = error.get("message") if isinstance(error, dict) else str(error)
                    raise AppServerError(f"{method}: {detail or error}")
                result = message.get("result")
                return result if isinstance(result, dict) else {}
            if "method" in message and "id" in message:
                self.reject_interactive_request(message)
            elif "method" in message:
                self.notifications.put(message)

    def next_notification(self, timeout: float) -> dict[str, Any]:
        try:
            return self.notifications.get_nowait()
        except queue.Empty:
            pass
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AppServerError("Timed out waiting for Codex App Server notification")
            try:
                message = self.inbox.get(timeout=remaining)
            except queue.Empty:
                proc = self.proc
                if proc is not None and proc.poll() is not None:
                    detail = " | ".join(self.stderr_tail[-3:])
                    raise AppServerError(f"Codex App Server stopped during summary. {detail}".strip())
                return {}
            if "method" in message and "id" in message:
                self.reject_interactive_request(message)
                continue
            if "method" in message:
                return message


def request_with_sandbox_dialects(
    client: AppServerClient,
    method: str,
    build_params: Any,
    timeout: float,
    dialects: tuple[SandboxDialect, ...] = (LEGACY_SANDBOX, CURRENT_SANDBOX),
) -> tuple[dict[str, Any], SandboxDialect]:
    """Try alternate sandbox syntax only after a clear schema rejection."""

    first_error: AppServerError | None = None
    for dialect in dialects:
        try:
            return client.request(method, build_params(dialect), timeout=timeout), dialect
        except AppServerError as exc:
            if first_error is None:
                first_error = exc
            if not is_schema_rejection(exc):
                raise
    assert first_error is not None
    raise first_error
