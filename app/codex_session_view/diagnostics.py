from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import tempfile
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .app_server import AppServerClient, choose_summary_model, read_conversation
from .metadata import read_json
from .paths import DEFAULT_PORT, Paths
from .version import VERSION


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    warning: bool = False

    @property
    def symbol(self) -> str:
        if self.ok:
            return "✓"
        return "!" if self.warning else "✗"


def _command_output(arguments: list[str], timeout: float = 5.0) -> tuple[int, str]:
    try:
        result = subprocess.run(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return result.returncode, result.stdout.strip()


def _schema_check(codex: str) -> Check:
    try:
        with tempfile.TemporaryDirectory(prefix="codex-session-view-schema-") as folder:
            result = subprocess.run(
                [codex, "app-server", "generate-json-schema", "--experimental", "--out", folder],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=15,
            )
            if result.returncode:
                return Check("App Server schema", False, result.stdout.strip()[-300:], warning=True)
            root = Path(folder) / "v2"
            turn = (root / "TurnStartParams.json").read_text(encoding="utf-8")
            thread = (root / "ThreadStartParams.json").read_text(encoding="utf-8")
            turn_value = "readOnly" if '"readOnly"' in turn else "read-only" if '"read-only"' in turn else "unknown"
            thread_value = "read-only" if '"read-only"' in thread else "readOnly" if '"readOnly"' in thread else "unknown"
            ok = turn_value != "unknown" and thread_value != "unknown"
            return Check("App Server schema", ok, f"turn={turn_value}, thread={thread_value}", warning=not ok)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Check("App Server schema", False, str(exc), warning=True)


def _skill_name(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    in_frontmatter = False
    for line in text.splitlines():
        if line.strip() == "---":
            in_frontmatter = not in_frontmatter
            continue
        if in_frontmatter and line.startswith("name:"):
            return line.split(":", 1)[1].strip().strip("\"'")
    return None


def _skill_copies(paths: Paths) -> list[Path]:
    if not paths.skill_root.is_dir():
        return []
    copies: list[Path] = []
    for folder in paths.skill_root.iterdir():
        skill_file = folder / "SKILL.md"
        if folder.is_dir() and skill_file.is_file() and _skill_name(skill_file) == "codex-session-view":
            copies.append(folder)
    return copies


def _hook_state(paths: Paths) -> tuple[bool, str]:
    if not paths.hooks.is_file():
        return False, "hooks.json missing"
    data = read_json(paths.hooks)
    hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    required = {"UserPromptSubmit", "Stop", "SessionEnd"}
    found: set[str] = set()
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            continue
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(handlers, list):
                continue
            for handler in handlers:
                command = handler.get("command", "") if isinstance(handler, dict) else ""
                if "codex-session-view" in str(command):
                    found.add(event)
    missing = required - found
    return not missing, "registered" if not missing else "missing " + ", ".join(sorted(missing))


def _server_health(port: int) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.5) as response:
            value = json.loads(response.read().decode("utf-8"))
        if response.status != 200 or not value.get("ok"):
            return False, f"HTTP {response.status}"
        if str(value.get("version")) != VERSION:
            return False, f"version mismatch: running {value.get('version', 'unknown')}, installed {VERSION}"
        return True, f"{value.get('version', 'unknown')} on 127.0.0.1:{port}"
    except Exception:
        return False, "stopped"


def _port_available(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _storage_writable(paths: Paths) -> tuple[bool, str]:
    try:
        paths.ensure_data_dirs()
        fd, filename = tempfile.mkstemp(prefix=".doctor.", dir=paths.data)
        os.write(fd, b"ok")
        os.fsync(fd)
        os.close(fd)
        Path(filename).unlink()
        return True, str(paths.data)
    except OSError as exc:
        return False, str(exc)


def _daemon_state(paths: Paths) -> Check:
    if not paths.pid.is_file():
        return Check("Daemon process", True, "no PID file")
    value = read_json(paths.pid)
    try:
        pid = int(value.get("pid"))
    except (TypeError, ValueError):
        try:
            pid = int(paths.pid.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return Check("Daemon process", False, "invalid PID file", warning=True)
    try:
        os.kill(pid, 0)
    except OSError:
        return Check("Daemon process", False, f"stale PID {pid}", warning=True)
    rc, command = _command_output(["ps", "-p", str(pid), "-o", "command="], timeout=2)
    if rc == 0 and "codex_session_view.server" in command:
        return Check("Daemon process", True, f"PID {pid}")
    return Check("Daemon process", False, f"PID {pid} belongs to another process", warning=True)


def run_doctor(
    paths: Paths | None = None,
    port: int = DEFAULT_PORT,
    client_factory: Callable[..., AppServerClient] = AppServerClient,
) -> list[Check]:
    paths = paths or Paths.discover()
    checks: list[Check] = []
    codex = os.environ.get("CODEX_SESSION_VIEW_CODEX_BIN") or shutil.which("codex")
    if codex:
        rc, output = _command_output([codex, "--version"])
        checks.append(Check("Codex CLI", rc == 0, output.splitlines()[-1] if output else codex))
        checks.append(_schema_check(codex))
    else:
        checks.append(Check("Codex CLI", False, "not found in PATH"))

    app_server_ok = False
    if codex:
        try:
            with client_factory(timeout=15, binary=codex) as client:
                app_server_ok = True
                checks.append(Check("Codex App Server", True, "initialize handshake"))
                try:
                    account = client.request("account/read", {"refreshToken": False}, timeout=10)
                    signed_in = not account.get("requiresOpenaiAuth") or bool(account.get("account"))
                    account_value = account.get("account") if isinstance(account.get("account"), dict) else {}
                    checks.append(Check("Authentication", signed_in, str(account_value.get("type") or "available") if signed_in else "sign-in required"))
                except Exception as exc:
                    checks.append(Check("Authentication", False, str(exc)))
                try:
                    listing = client.request(
                        "thread/list",
                        {"limit": 1, "sortKey": "updated_at", "sortDirection": "desc"},
                        timeout=15,
                    )
                    rows = [row for row in listing.get("data") or [] if isinstance(row, dict)]
                    if rows and rows[0].get("id"):
                        conversation = read_conversation(client, str(rows[0]["id"]))
                        detail = f"thread/read ok ({conversation.turn_count} turns in sample)"
                    else:
                        detail = "thread/list ok; no stored threads"
                    checks.append(Check("Conversation history", True, detail))
                except Exception as exc:
                    checks.append(Check("Conversation history", False, str(exc)))
                try:
                    model, effort = choose_summary_model(client)
                    checks.append(Check("Summary model", bool(model), f"{model or 'unavailable'} / {effort or 'default'}"))
                except Exception as exc:
                    checks.append(Check("Summary model", False, str(exc)))
        except Exception as exc:
            checks.append(Check("Codex App Server", False, str(exc)))
    if codex and not app_server_ok:
        checks.append(Check("Authentication", False, "not tested"))
        checks.append(Check("Conversation history", False, "not tested"))
        checks.append(Check("Summary model", False, "not tested"))

    copies = _skill_copies(paths)
    if len(copies) == 1 and copies[0] == paths.skill:
        checks.append(Check("Skill", True, str(paths.skill)))
    elif not copies:
        checks.append(Check("Skill", False, "not installed"))
    else:
        checks.append(Check("Skill", False, f"{len(copies)} discovered copies"))

    hooks_ok, hooks_detail = _hook_state(paths)
    checks.append(Check("Hooks", hooks_ok, hooks_detail))
    service_ok, service_detail = _server_health(port)
    checks.append(Check("Local reader", service_ok, service_detail, warning=not service_ok))
    checks.append(_daemon_state(paths))
    if service_ok:
        checks.append(Check("Port health", True, "owned by Codex Session View"))
    else:
        available = _port_available(port)
        checks.append(Check("Port health", available, "available" if available else "occupied by another process"))
    storage_ok, storage_detail = _storage_writable(paths)
    checks.append(Check("Storage", storage_ok, storage_detail))
    try:
        webbrowser.get()
        checks.append(Check("Browser opener", True, "available"))
    except webbrowser.Error as exc:
        checks.append(Check("Browser opener", False, str(exc), warning=True))
    return checks


def render_doctor(checks: list[Check]) -> str:
    lines = [f"Codex Session View {VERSION}", ""]
    width = max(len(check.name) for check in checks) + 2
    for check in checks:
        detail = f" {check.detail}" if check.detail else ""
        lines.append(f"{check.name:<{width}} {check.symbol}{detail}")
    lines.append("")
    failures = [check for check in checks if not check.ok and not check.warning]
    warnings = [check for check in checks if not check.ok and check.warning]
    if failures:
        lines.append(f"{len(failures)} required check(s) failed.")
    elif warnings:
        lines.append(f"Core checks pass; {len(warnings)} warning(s).")
    else:
        lines.append("Everything looks good.")
    return "\n".join(lines)


def doctor_exit_code(checks: list[Check]) -> int:
    return 2 if any(not check.ok and not check.warning for check in checks) else 0
