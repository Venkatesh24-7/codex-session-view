from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


APP_NAME = "codex-session-view"
DEFAULT_PORT = 4782


@dataclass(frozen=True)
class Paths:
    home: Path
    data: Path
    tracked: Path
    legacy: Path
    logs: Path
    backups: Path
    pid: Path
    server_log: Path
    skill_root: Path
    skill: Path
    hooks: Path

    @classmethod
    def discover(cls) -> "Paths":
        home = Path.home().resolve()
        data_override = os.environ.get("CODEX_SESSION_VIEW_DATA")
        data = Path(data_override).expanduser().resolve() if data_override else home / ".local" / "share" / APP_NAME
        skill_root = home / ".agents" / "skills"
        return cls(
            home=home,
            data=data,
            tracked=data / "tracked",
            legacy=data / "legacy",
            logs=data / "logs",
            backups=data / "backups",
            pid=data / "server.pid",
            server_log=data / "logs" / "server.log",
            skill_root=skill_root,
            skill=skill_root / APP_NAME,
            hooks=home / ".codex" / "hooks.json",
        )

    def ensure_data_dirs(self) -> None:
        for path in (self.tracked, self.legacy, self.logs, self.backups / "skills"):
            path.mkdir(parents=True, exist_ok=True, mode=0o700)

    def assert_safe_data_path(self, target: Path) -> None:
        target = target.expanduser().resolve(strict=False)
        data = self.data.resolve(strict=False)
        if target == data or data not in target.parents:
            raise ValueError(f"Refusing path outside Codex Session View data root: {target}")
