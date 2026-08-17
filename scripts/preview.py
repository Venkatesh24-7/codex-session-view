#!/usr/bin/env python3
"""Serve synthetic UI fixture on loopback for visual development."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "web" / "index.html"
FIXTURE = ROOT / "tests" / "fixtures" / "ui_state.json"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format: str, *_args: object) -> None:
        return

    def send_body(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        if path == "/api/health":
            self.send_body(b'{"ok":true,"preview":true}', "application/json")
        elif path == "/api/sessions":
            body = json.dumps({"sessions": [{
                "thread_id": fixture["thread_id"],
                "repo_name": fixture["repo_name"],
                "goal": fixture["summary"]["goal"],
            }]}).encode()
            self.send_body(body, "application/json")
        elif path == "/api/session/fixture":
            self.send_body(json.dumps(fixture).encode(), "application/json")
        elif path == "/api/events":
            self.send_body(b": preview\n\n", "text/event-stream")
        elif path == "/" or path == "/session/fixture":
            self.send_body(HTML.read_bytes(), "text/html; charset=utf-8")
        else:
            self.send_body(b'{"error":"not found"}', "application/json", 404)

    def do_POST(self) -> None:
        self.send_body(b'{"ok":true,"status":"preview"}', "application/json", 202)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=4873)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Preview: http://127.0.0.1:{args.port}/session/fixture", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
