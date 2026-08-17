from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

import build_backend


class BuildBackendTests(unittest.TestCase):
    def test_offline_wheel_contains_cli_and_reader(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            name = build_backend.build_wheel(folder)
            wheel = Path(folder) / name
            with zipfile.ZipFile(wheel) as archive:
                names = set(archive.namelist())
                record = archive.read("codex_session_view-1.0.0.dist-info/RECORD").decode("utf-8")
            self.assertIn("codex_session_view/cli.py", names)
            self.assertIn("codex_session_view/web/index.html", names)
            self.assertIn("codex_session_view/VERSION", names)
            self.assertIn("codex_session_view/web/index.html,sha256=", record)


if __name__ == "__main__":
    unittest.main()
