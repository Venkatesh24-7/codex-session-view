"""Dependency-free PEP 517 backend for Codex Session View's optional wheel."""

from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import os
import tarfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
DIST = "codex_session_view"
DIST_INFO = f"{DIST}-{VERSION}.dist-info"
WHEEL_NAME = f"{DIST}-{VERSION}-py3-none-any.whl"


def _metadata() -> str:
    return (
        "Metadata-Version: 2.3\n"
        "Name: codex-session-view\n"
        f"Version: {VERSION}\n"
        "Summary: Local, explicitly opt-in reader for Codex conversations\n"
        "Requires-Python: >=3.10\n"
        "License: Proprietary\n"
        "\n"
    )


def _wheel_metadata() -> str:
    return "Wheel-Version: 1.0\nGenerator: codex-session-view\nRoot-Is-Purelib: true\nTag: py3-none-any\n"


def _entry_points() -> str:
    return "[console_scripts]\ncodex-session-view = codex_session_view.cli:main\n"


def _wheel_files() -> list[tuple[str, bytes, int]]:
    files: list[tuple[str, bytes, int]] = []
    package = ROOT / "app" / DIST
    for path in sorted(package.glob("*.py")):
        files.append((f"{DIST}/{path.name}", path.read_bytes(), 0o644))
    files.append((f"{DIST}/VERSION", (ROOT / "VERSION").read_bytes(), 0o644))
    files.append((f"{DIST}/web/index.html", (ROOT / "web" / "index.html").read_bytes(), 0o644))
    files.extend((
        (f"{DIST_INFO}/METADATA", _metadata().encode(), 0o644),
        (f"{DIST_INFO}/WHEEL", _wheel_metadata().encode(), 0o644),
        (f"{DIST_INFO}/entry_points.txt", _entry_points().encode(), 0o644),
    ))
    return files


def _record_line(path: str, data: bytes) -> tuple[str, str, str]:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
    return path, f"sha256={digest}", str(len(data))


def get_requires_for_build_wheel(config_settings=None) -> list[str]:
    return []


def get_requires_for_build_sdist(config_settings=None) -> list[str]:
    return []


def prepare_metadata_for_build_wheel(metadata_directory: str, config_settings=None) -> str:
    target = Path(metadata_directory) / DIST_INFO
    target.mkdir(parents=True, exist_ok=True)
    (target / "METADATA").write_text(_metadata(), encoding="utf-8")
    (target / "WHEEL").write_text(_wheel_metadata(), encoding="utf-8")
    (target / "entry_points.txt").write_text(_entry_points(), encoding="utf-8")
    return DIST_INFO


def build_wheel(wheel_directory: str, config_settings=None, metadata_directory=None) -> str:
    destination = Path(wheel_directory)
    destination.mkdir(parents=True, exist_ok=True)
    wheel = destination / WHEEL_NAME
    records: list[tuple[str, str, str]] = []
    with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data, mode in _wheel_files():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (mode & 0xFFFF) << 16
            archive.writestr(info, data)
            records.append(_record_line(name, data))
        record_name = f"{DIST_INFO}/RECORD"
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerows(records)
        writer.writerow((record_name, "", ""))
        info = zipfile.ZipInfo(record_name, date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        archive.writestr(info, buffer.getvalue().encode("utf-8"))
    return wheel.name


def build_sdist(sdist_directory: str, config_settings=None) -> str:
    destination = Path(sdist_directory)
    destination.mkdir(parents=True, exist_ok=True)
    filename = f"codex-session-view-{VERSION}.tar.gz"
    output = destination / filename
    include = (
        "README.md", "CHANGELOG.md", "CONTRIBUTING.md", "LICENSE", "VERSION", "pyproject.toml", "build_backend.py",
        "app", "docs", "skill", "scripts", "web",
    )
    files: list[Path] = []
    for name in include:
        path = ROOT / name
        files.extend([path] if path.is_file() else [item for item in path.rglob("*") if item.is_file()])
    with output.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode="w") as archive:
                for path in sorted(files):
                    relative = path.relative_to(ROOT)
                    data = path.read_bytes()
                    info = tarfile.TarInfo(f"codex-session-view-{VERSION}/{relative.as_posix()}")
                    info.size = len(data)
                    info.mtime = 0
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    info.mode = 0o755 if os.access(path, os.X_OK) else 0o644
                    archive.addfile(info, io.BytesIO(data))
    return filename
