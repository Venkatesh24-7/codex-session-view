from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from codex_session_view.server import LoopbackHTTPServer, ReaderHandler
from test_metadata import test_paths


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        ReaderHandler.paths = test_paths(Path(self.folder.name))
        self.server = LoopbackHTTPServer(("127.0.0.1", 0), ReaderHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.folder.cleanup()

    def request(self, method: str, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        body = response.read()
        result = response.status, dict(response.getheaders()), body
        connection.close()
        return result

    def test_health_is_loopback_and_hardened(self) -> None:
        status, headers, body = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        value = json.loads(body)
        self.assertEqual(value["bind"], "127.0.0.1")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("object-src 'none'", headers["Content-Security-Policy"])

    def test_dns_rebinding_host_is_rejected(self) -> None:
        status, _, _ = self.request("GET", "/api/health", {"Host": "attacker.example"})
        self.assertEqual(status, 403)

    def test_cross_origin_write_is_rejected(self) -> None:
        status, _, _ = self.request(
            "POST",
            "/api/notify",
            {"Origin": "https://attacker.example", "Content-Length": "0"},
        )
        self.assertEqual(status, 403)

    def test_reader_asset_serves_without_external_dependencies(self) -> None:
        status, _, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Codex Session View", body)
        self.assertNotIn(b"https://cdn", body)


if __name__ == "__main__":
    unittest.main()
