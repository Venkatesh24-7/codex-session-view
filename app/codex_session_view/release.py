from __future__ import annotations

import gzip
import hashlib
import io
import os
import tarfile
from pathlib import Path

from .version import VERSION


INCLUDE_ROOTS = (
    ".gitignore",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    "VERSION",
    "pyproject.toml",
    "build_backend.py",
    "app",
    "docs",
    "skill",
    "scripts/install-local.sh",
    "scripts/uninstall.sh",
    "web",
)


def _included_files(repo: Path) -> list[Path]:
    files: list[Path] = []
    for value in INCLUDE_ROOTS:
        path = repo / value
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(
                item for item in path.rglob("*")
                if item.is_file() and "__pycache__" not in item.parts and not item.name.endswith((".pyc", ".pyo"))
            )
    return sorted(set(files), key=lambda item: item.relative_to(repo).as_posix())


def build_release(repo: Path, output: Path) -> tuple[Path, Path]:
    repo = repo.resolve()
    version = (repo / "VERSION").read_text(encoding="utf-8").strip()
    if version != VERSION:
        raise RuntimeError(f"Repository version {version!r} does not match package {VERSION!r}")
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / f"codex-session-view-{VERSION}.tar.gz"
    root_name = f"codex-session-view-{VERSION}"

    with artifact.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
                for path in _included_files(repo):
                    relative = path.relative_to(repo)
                    data = path.read_bytes()
                    info = tarfile.TarInfo(f"{root_name}/{relative.as_posix()}")
                    info.size = len(data)
                    info.mtime = 0
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    executable = relative.as_posix().endswith(".sh") or relative.as_posix() == "skill/scripts/hook.py"
                    info.mode = 0o755 if executable else 0o644
                    archive.addfile(info, io.BytesIO(data))

    checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
    sums = output / "SHA256SUMS"
    sums.write_text(f"{checksum}  {artifact.name}\n", encoding="utf-8")
    return artifact, sums
