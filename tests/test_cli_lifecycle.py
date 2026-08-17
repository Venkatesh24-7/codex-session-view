from __future__ import annotations

import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from codex_session_view.cli import _read_pid, health, start, stop
from test_metadata import test_paths


def available_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class CliLifecycleTests(unittest.TestCase):
    def test_legacy_plain_pid_file_is_supported_for_safe_migration(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "server.pid"
            path.write_text("40345\n", encoding="utf-8")
            self.assertEqual(_read_pid(path), 40345)

    def test_start_health_stop(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            port = available_port()
            with patch.dict(os.environ, {"CODEX_SESSION_VIEW_DATA": str(paths.data)}):
                start(paths, port)
                try:
                    value = health(port)
                    self.assertIsNotNone(value)
                    self.assertEqual(value["bind"], "127.0.0.1")
                    self.assertTrue(paths.pid.is_file())
                finally:
                    self.assertTrue(stop(paths))
            self.assertIsNone(health(port))


if __name__ == "__main__":
    unittest.main()
