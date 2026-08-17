from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import sys
from pathlib import Path
from typing import Any

from .metadata import atomic_write_json, is_tracked, read_json, save_state, state_path
from .paths import APP_NAME, Paths
from .version import VERSION


HOOK_MARKER = "codex-session-view/scripts/hook.py"
REQUIRED_EVENTS = ("UserPromptSubmit", "Stop", "SessionEnd")


def _timestamp() -> str:
    return time.strftime("%Y%m%d%H%M%S")


def _skill_name(folder: Path) -> str | None:
    skill = folder / "SKILL.md"
    if not skill.is_file():
        return None
    try:
        text = skill.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"(?m)^name:\s*[\"']?([^\"'\s]+)", text)
    return match.group(1).strip() if match else None


def _validate_source(source: Path) -> Path:
    source = source.expanduser().resolve()
    required = (
        source / "VERSION",
        source / "app" / "codex_session_view" / "cli.py",
        source / "web" / "index.html",
        source / "skill" / "SKILL.md",
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError("Invalid release source; missing: " + ", ".join(missing))
    version = (source / "VERSION").read_text(encoding="utf-8").strip()
    if version != VERSION:
        raise RuntimeError(f"Source version {version!r} does not match runtime {VERSION!r}")
    return source


def _release_manifest(root: Path) -> dict[str, dict[str, Any]]:
    """Describe immutable release inputs without trusting an existing manifest."""

    manifest: dict[str, dict[str, Any]] = {}
    candidates = [root / "VERSION"]
    for directory in ("app", "web", "skill", "scripts"):
        base = root / directory
        if base.is_dir():
            candidates.extend(path for path in base.rglob("*") if path.is_file())
    for path in sorted(candidates, key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        manifest[relative] = {
            "sha256": digest.hexdigest(),
            "executable": bool(path.stat().st_mode & stat.S_IXUSR),
        }
    return manifest


def _copy_release(source: Path, destination: Path) -> None:
    expected_manifest = _release_manifest(source)
    if destination.exists():
        if _release_manifest(destination) == expected_manifest:
            return
        raise RuntimeError(
            f"Release {VERSION} is already installed with different contents; "
            "bump VERSION before replacing an immutable release"
        )
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = Path(tempfile.mkdtemp(prefix=f".{VERSION}.", dir=destination.parent))
    try:
        shutil.copytree(source / "app", staging / "app")
        shutil.copytree(source / "web", staging / "web")
        shutil.copytree(source / "skill", staging / "skill")
        shutil.copytree(source / "scripts", staging / "scripts")
        shutil.copy2(source / "VERSION", staging / "VERSION")
        atomic_write_json(staging / ".manifest.json", {
            "version": VERSION,
            "files": expected_manifest,
        })
        os.replace(staging, destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def _switch_current(paths: Paths, release: Path) -> None:
    current = paths.data / "current"
    temporary = paths.data / f".current.{os.getpid()}"
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(release)
    os.replace(temporary, current)


def _backup_discovered_skills(paths: Paths, moved: list[tuple[Path, Path]]) -> None:
    paths.skill_root.mkdir(parents=True, exist_ok=True)
    backup_root = paths.backups / "skills"
    backup_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for index, folder in enumerate(list(paths.skill_root.iterdir())):
        if not folder.is_dir() or _skill_name(folder) != APP_NAME:
            continue
        destination = backup_root / f"{folder.name}.{_timestamp()}.{index}"
        counter = 1
        while destination.exists():
            destination = backup_root / f"{folder.name}.{_timestamp()}.{index}.{counter}"
            counter += 1
        shutil.move(str(folder), destination)
        moved.append((folder, destination))


def _install_skill(paths: Paths, release: Path, moved: list[tuple[Path, Path]]) -> None:
    _backup_discovered_skills(paths, moved)
    staging = paths.skill_root / f".{APP_NAME}.{os.getpid()}"
    if staging.exists():
        shutil.rmtree(staging)
    shutil.copytree(release / "skill", staging)
    hook = staging / "scripts" / "hook.py"
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    os.replace(staging, paths.skill)


def _remove_owned_hooks(data: dict[str, Any]) -> dict[str, Any]:
    result = dict(data)
    hooks = dict(result.get("hooks")) if isinstance(result.get("hooks"), dict) else {}
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            continue
        kept: list[Any] = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept.append(group)
                continue
            handlers = []
            for handler in group["hooks"]:
                command = handler.get("command", "") if isinstance(handler, dict) else ""
                if HOOK_MARKER not in str(command):
                    handlers.append(handler)
            if handlers:
                clone = dict(group)
                clone["hooks"] = handlers
                kept.append(clone)
        hooks[event] = kept
    result["hooks"] = hooks
    return result


def _read_and_validate_hooks(paths: Paths) -> tuple[dict[str, Any], bool]:
    if not paths.hooks.exists():
        return {}, False
    try:
        data = json.loads(paths.hooks.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Cannot parse existing hooks file: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError("Existing hooks file must contain a JSON object")
    return data, True


def _write_hooks(paths: Paths, install: bool) -> tuple[Path | None, bool]:
    paths.hooks.parent.mkdir(parents=True, exist_ok=True)
    data, existed = _read_and_validate_hooks(paths)
    backup: Path | None = None
    if existed:
        backup = paths.backups / "hooks" / f"hooks.json.{_timestamp()}"
        backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copy2(paths.hooks, backup)
    data = _remove_owned_hooks(data)
    if install:
        command = f'python3 "{paths.skill / "scripts" / "hook.py"}"'
        hooks = data.setdefault("hooks", {})
        for event in REQUIRED_EVENTS:
            hooks.setdefault(event, []).append({
                "hooks": [{"type": "command", "command": command, "timeout": 5}],
            })
    atomic_write_json(paths.hooks, data)
    return backup, existed


def _install_cli(paths: Paths) -> tuple[Path | None, bool]:
    bin_dir = paths.home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / APP_NAME
    existed = target.exists()
    backup: Path | None = None
    if existed:
        backup = paths.backups / "bin" / f"{APP_NAME}.{_timestamp()}"
        backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copy2(target, backup)
    script = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'app_root="$HOME/.local/share/codex-session-view/current/app"\n'
        'export PYTHONPATH="$app_root${PYTHONPATH:+:$PYTHONPATH}"\n'
        'exec python3 -m codex_session_view.cli "$@"\n'
    )
    temporary = target.with_name(f".{target.name}.{os.getpid()}")
    temporary.write_text(script, encoding="utf-8")
    temporary.chmod(0o755)
    os.replace(temporary, target)
    return backup, existed


def migrate_metadata(paths: Paths) -> None:
    """Normalize tracked metadata and quarantine old automatic-dashboard state."""

    paths.ensure_data_dirs()
    for path in list(paths.tracked.glob("*.json")):
        state = read_json(path)
        if not state or not is_tracked(state):
            destination = paths.legacy / f"old-tracked-{_timestamp()}-{path.name}"
            paths.assert_safe_data_path(path)
            shutil.move(str(path), destination)
            continue
        thread_id = str(state.get("thread_id") or state.get("session_id") or path.stem)
        save_state(paths, thread_id, state)
        normalized = state_path(paths, thread_id)
        if path != normalized:
            paths.assert_safe_data_path(path)
            path.unlink(missing_ok=True)

    for directory_name in ("sessions", "archived"):
        source = paths.data / directory_name
        if not source.is_dir():
            continue
        paths.assert_safe_data_path(source)
        for path in list(source.glob("*.json")):
            state = read_json(path)
            if state and is_tracked(state):
                thread_id = str(state.get("thread_id") or state.get("session_id") or path.stem)
                save_state(paths, thread_id, state)
                path.unlink(missing_ok=True)
            else:
                destination = paths.legacy / f"{directory_name}-{_timestamp()}-{path.name}"
                shutil.move(str(path), destination)


def _restore_file(target: Path, backup: Path | None, existed: bool) -> None:
    if existed and backup and backup.is_file():
        shutil.copy2(backup, target)
    elif not existed:
        target.unlink(missing_ok=True)


def _restore_current(paths: Paths, previous: str | None) -> None:
    current = paths.data / "current"
    if previous is None:
        current.unlink(missing_ok=True)
        return
    temporary = paths.data / f".current.rollback.{os.getpid()}"
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(previous)
    os.replace(temporary, current)


def install(source: Path, paths: Paths | None = None) -> None:
    if sys.version_info < (3, 10):
        raise RuntimeError("Codex Session View requires Python 3.10 or newer")
    paths = paths or Paths.discover()
    paths.ensure_data_dirs()
    source = _validate_source(source)
    _read_and_validate_hooks(paths)
    release = paths.data / "releases" / VERSION
    _copy_release(source, release)
    current = paths.data / "current"
    previous_current = os.readlink(current) if current.is_symlink() else None
    moved_skills: list[tuple[Path, Path]] = []
    hooks_backup: Path | None = None
    hooks_existed = paths.hooks.exists()
    cli_backup: Path | None = None
    cli_existed = (paths.home / ".local" / "bin" / APP_NAME).exists()
    try:
        _switch_current(paths, release)
        _install_skill(paths, release, moved_skills)
        hooks_backup, hooks_existed = _write_hooks(paths, install=True)
        cli_backup, cli_existed = _install_cli(paths)
        migrate_metadata(paths)
    except Exception:
        _restore_current(paths, previous_current)
        if paths.skill.is_dir() and _skill_name(paths.skill) == APP_NAME:
            shutil.rmtree(paths.skill)
        for original, backup in reversed(moved_skills):
            if backup.exists() and not original.exists():
                shutil.move(str(backup), original)
        _restore_file(paths.hooks, hooks_backup, hooks_existed)
        _restore_file(paths.home / ".local" / "bin" / APP_NAME, cli_backup, cli_existed)
        raise
    atomic_write_json(paths.data / "installation.json", {
        "version": VERSION,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "release": str(release),
    })


def uninstall(paths: Paths | None = None) -> None:
    paths = paths or Paths.discover()
    paths.ensure_data_dirs()
    _write_hooks(paths, install=False)
    if paths.skill.is_dir() and _skill_name(paths.skill) == APP_NAME:
        destination = paths.backups / "uninstall" / f"skill.{_timestamp()}"
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.move(str(paths.skill), destination)
    cli = paths.home / ".local" / "bin" / APP_NAME
    if cli.is_file():
        try:
            text = cli.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if "codex-session-view/current/app" in text:
            cli.unlink()
    current = paths.data / "current"
    if current.is_symlink():
        current.unlink()
    # Tracked metadata, summaries, logs, backups, and release rollback copies remain intact.


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codex-session-view-install")
    commands = parser.add_subparsers(dest="command", required=True)
    install_parser = commands.add_parser("install")
    install_parser.add_argument("--source", type=Path, required=True)
    commands.add_parser("uninstall")
    args = parser.parse_args(arguments)
    if args.command == "install":
        install(args.source)
        print(f"Codex Session View {VERSION} installed.")
    else:
        uninstall()
        print("Codex Session View integration removed. Local summaries and backups were preserved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
