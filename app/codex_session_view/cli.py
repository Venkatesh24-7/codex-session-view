from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from .diagnostics import doctor_exit_code, render_doctor, run_doctor
from .installation import uninstall as uninstall_integration
from .metadata import atomic_write_json, delete_state, saved_rows
from .paths import DEFAULT_PORT, Paths
from .version import VERSION


_STARTED_PROCESSES: dict[int, subprocess.Popen[bytes]] = {}


def health(port: int) -> dict[str, object] | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.5) as response:
            value = json.loads(response.read().decode("utf-8"))
        return value if response.status == 200 and isinstance(value, dict) and value.get("ok") else None
    except Exception:
        return None


def _pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def _process_command(pid: int) -> str:
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        )
        return result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _read_pid(path: Path) -> int:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict):
            value = value.get("pid")
        return int(value)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return 0


def start(paths: Paths, port: int) -> None:
    existing = health(port)
    if existing and str(existing.get("version")) == VERSION:
        return
    if existing:
        if not stop(paths):
            raise RuntimeError(f"Port {port} serves another Codex Session View version and has no owned PID")
    paths.ensure_data_dirs()
    log = paths.server_log.open("ab", buffering=0)
    try:
        process = subprocess.Popen(
            [sys.executable, "-m", "codex_session_view.server", "--port", str(port)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
            close_fds=True,
        )
    finally:
        log.close()
    _STARTED_PROCESSES[process.pid] = process
    atomic_write_json(paths.pid, {"pid": process.pid, "port": port, "version": VERSION})
    for _ in range(100):
        if health(port):
            return
        if process.poll() is not None:
            break
        time.sleep(0.05)
    raise RuntimeError(f"Reader failed to start. See {paths.server_log}")


def stop(paths: Paths) -> bool:
    pid = _read_pid(paths.pid)
    if not pid or not _pid_running(pid):
        paths.pid.unlink(missing_ok=True)
        return False
    command = _process_command(pid)
    owned_markers = ("codex_session_view.server", "codex-session-view/scripts/server.py")
    if not any(marker in command for marker in owned_markers):
        raise RuntimeError(f"PID {pid} is not Codex Session View; refusing to signal it")
    os.kill(pid, signal.SIGTERM)
    child = _STARTED_PROCESSES.pop(pid, None)
    if child is not None:
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
    for _ in range(30):
        if not _pid_running(pid):
            break
        time.sleep(0.1)
    paths.pid.unlink(missing_ok=True)
    return True


def print_saved(paths: Paths) -> None:
    rows = saved_rows(paths)
    if not rows:
        print("No saved Codex threads. Type $codex-session-view inside a Codex thread.")
        return
    for row in rows:
        title = row.get("goal") or row.get("repo_name") or "Codex thread"
        print(f"{str(row.get('thread_id') or '')[:12]:12}  {str(title)[:100]}")


def latest_thread_id(paths: Paths) -> str | None:
    rows = saved_rows(paths)
    return str(rows[0]["thread_id"]) if rows else None


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codex-session-view")
    parser.add_argument("--port", type=int, default=int(os.environ.get("CODEX_SESSION_VIEW_PORT", DEFAULT_PORT)))
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("version")
    commands.add_parser("status")
    commands.add_parser("list")
    commands.add_parser("doctor")
    start_parser = commands.add_parser("start")
    start_parser.add_argument("--port", dest="command_port", type=int)
    commands.add_parser("stop")
    open_parser = commands.add_parser("open")
    open_parser.add_argument("thread_id", nargs="?")
    summary_parser = commands.add_parser("summary")
    summary_parser.add_argument("thread_id", nargs="?")
    update_parser = commands.add_parser("update")
    update_parser.add_argument("--source", type=Path)
    rollback_parser = commands.add_parser("rollback")
    rollback_parser.add_argument("version", nargs="?")
    uninstall_parser = commands.add_parser("uninstall")
    uninstall_parser.add_argument("--yes", action="store_true")
    delete_parser = commands.add_parser("delete")
    delete_parser.add_argument("thread_id")
    args = parser.parse_args(arguments)
    command = args.command or "open"
    port = getattr(args, "command_port", None) or args.port
    paths = Paths.discover()

    try:
        if command == "version":
            print(VERSION)
        elif command == "status":
            value = health(port)
            if value:
                print(f"running {value.get('version', 'unknown')} on 127.0.0.1:{port}")
            else:
                print("stopped")
                return 1
        elif command == "start":
            start(paths, port)
            print(f"http://127.0.0.1:{port}")
        elif command == "stop":
            print("stopped" if stop(paths) else "not running")
        elif command == "list":
            print_saved(paths)
        elif command == "doctor":
            checks = run_doctor(paths, port)
            print(render_doctor(checks))
            return doctor_exit_code(checks)
        elif command == "delete":
            print("removed" if delete_state(paths, args.thread_id) else "saved thread not found")
        elif command == "summary":
            thread_id = args.thread_id or latest_thread_id(paths)
            if not thread_id:
                raise RuntimeError("No saved Codex thread to update")
            result = subprocess.run(
                [sys.executable, "-m", "codex_session_view.worker", "summary", "--thread-id", thread_id]
            )
            return result.returncode
        elif command == "update":
            source = args.source
            if source is None:
                raise RuntimeError("No update channel configured; pass --source /path/to/release")
            source = source.expanduser().resolve()
            installer = source / "scripts" / "install-local.sh"
            if not installer.is_file():
                raise RuntimeError(f"Release installer missing: {installer}")
            result = subprocess.run([str(installer)], cwd=source)
            if result.returncode:
                return result.returncode
            installed_version = (source / "VERSION").read_text(encoding="utf-8").strip()
            print(f"updated to {installed_version}")
        elif command == "uninstall":
            confirmed = args.yes
            if not confirmed and sys.stdin.isatty():
                answer = input("Remove Codex Session View integration? Local summaries stay preserved. [y/N] ")
                confirmed = answer.strip().lower() in ("y", "yes")
            if not confirmed:
                raise RuntimeError("uninstall cancelled; use --yes for non-interactive uninstall")
            stop(paths)
            uninstall_integration(paths)
            print("integration removed; local summaries and backups preserved")
        elif command == "rollback":
            releases = paths.data / "releases"
            current = (paths.data / "current").resolve().name if (paths.data / "current").is_symlink() else None
            candidates = sorted(
                (path for path in releases.iterdir() if path.is_dir() and path.name != current),
                key=lambda path: tuple(int(part) if part.isdigit() else 0 for part in path.name.split(".")),
                reverse=True,
            ) if releases.is_dir() else []
            target = releases / args.version if args.version else (candidates[0] if candidates else None)
            if target is None or not target.is_dir():
                raise RuntimeError("No rollback release available")
            installer = target / "scripts" / "install-local.sh"
            if not installer.is_file():
                raise RuntimeError(f"Rollback release is incomplete: {target}")
            result = subprocess.run([str(installer)], cwd=target)
            if result.returncode:
                return result.returncode
            print(f"rolled back to {target.name}")
        elif command == "open":
            start(paths, port)
            thread_id = args.thread_id or latest_thread_id(paths)
            url = f"http://127.0.0.1:{port}" + (f"/session/{thread_id}" if thread_id else "/")
            webbrowser.open_new_tab(url)
            print(url)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"codex-session-view: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
