from __future__ import annotations

import argparse
import json
import queue
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from .app_server import AppServerClient, read_conversation, resolve_thread_id
from .errors import SessionViewError
from .logging_utils import configure_logging, log_exception
from .metadata import activation_turn_id, delete_state, is_tracked, load_state, save_state, saved_rows
from .paths import DEFAULT_PORT, Paths
from .version import VERSION


class EventHub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: set[queue.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        client: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=100)
        with self._lock:
            self._clients.add(client)
        return client

    def unsubscribe(self, client: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._clients.discard(client)

    def count(self) -> int:
        with self._lock:
            return len(self._clients)

    def publish(self, payload: dict[str, Any]) -> None:
        with self._lock:
            clients = list(self._clients)
        for client in clients:
            try:
                client.put_nowait(payload)
            except queue.Full:
                try:
                    client.get_nowait()
                    client.put_nowait(payload)
                except (queue.Empty, queue.Full):
                    pass


HUB = EventHub()
SUMMARY_LOCK = threading.Lock()
SUMMARIZING: set[str] = set()


def web_asset() -> Path:
    source = Path(__file__).resolve().parents[2] / "web" / "index.html"
    if source.is_file():
        return source
    return Path(__file__).resolve().parent / "web" / "index.html"


def hydrate_state(paths: Paths, thread_id: str) -> tuple[dict[str, Any], int]:
    logger = configure_logging(paths, "codex_session_view.server")
    state = load_state(paths, thread_id)
    if not is_tracked(state):
        return {"error": "Saved thread not found.", "error_code": "not_tracked"}, 404
    activation_id = activation_turn_id(state)
    excluded = {activation_id} if activation_id else set()
    try:
        with AppServerClient(timeout=25) as client:
            resolved = str(state.get("codex_thread_id") or "") or resolve_thread_id(
                client, thread_id, activation_id
            )
            if state.get("codex_thread_id") != resolved:
                state["codex_thread_id"] = resolved
                save_state(paths, thread_id, state)
            conversation = read_conversation(client, resolved, excluded)
        payload = dict(state)
        payload["messages"] = conversation.messages
        payload["turn_count"] = conversation.turn_count
        payload["thread_status"] = conversation.thread.get("status")
        payload["thread_name"] = conversation.thread.get("name")
        payload["history_source"] = "codex-app-server"
        payload["conversation_error"] = None
        summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
        if summary.get("turn_count") is not None:
            payload["turns_since_summary"] = max(
                0, conversation.turn_count - int(summary.get("turn_count") or 0)
            )
        payload.pop("last_error", None)
        return payload, 200
    except Exception as exc:
        log_exception(logger, "conversation-read-failed", thread_id, exc)
        payload = dict(state)
        payload.pop("last_error", None)
        payload["messages"] = []
        payload["turn_count"] = None
        payload["conversation_error"] = "Could not read this Codex thread. Retry."
        payload["conversation_error_code"] = (
            exc.code if isinstance(exc, SessionViewError) else "conversation_read_failed"
        )
        payload["history_source"] = "unavailable"
        return payload, 200


def run_summary(paths: Paths, thread_id: str) -> None:
    logger = configure_logging(paths, "codex_session_view.server")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "codex_session_view.worker", "summary", "--thread-id", thread_id],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=240,
        )
        if result.returncode:
            logger.error("summary worker failed thread=%s rc=%s stderr=%s", thread_id, result.returncode, result.stderr[-2000:])
            HUB.publish({"type": "summary-error", "thread_id": thread_id, "error_code": "summary_failed"})
    except Exception as exc:
        log_exception(logger, "summary-worker-failed", thread_id, exc)
        state = load_state(paths, thread_id)
        if is_tracked(state):
            state["summary_status"] = "error"
            state["last_error_code"] = "summary_failed"
            save_state(paths, thread_id, state)
        HUB.publish({"type": "summary-error", "thread_id": thread_id, "error_code": "summary_failed"})
    finally:
        with SUMMARY_LOCK:
            SUMMARIZING.discard(thread_id)


class ReaderHandler(BaseHTTPRequestHandler):
    server_version = f"CodexSessionView/{VERSION}"
    protocol_version = "HTTP/1.1"
    paths: Paths = Paths.discover()

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _is_loopback_request(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _valid_host(self) -> bool:
        host = self.headers.get("Host", "").split(":", 1)[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1")

    def _valid_write_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return self._is_loopback_request()
        parsed = urlparse(origin)
        return parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")

    def _security_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'",
        )

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._security_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_html(self) -> None:
        try:
            body = web_asset().read_bytes()
        except OSError:
            self.send_json({"error": "Reader UI unavailable.", "error_code": "asset_missing"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self._security_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 64 * 1024:
                return {}
            raw = self.rfile.read(length) if length else b"{}"
            value = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return value if isinstance(value, dict) else {}

    def serve_events(self) -> None:
        client = HUB.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    payload = client.get(timeout=20)
                    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    self.wfile.write(b"data: " + encoded + b"\n\n")
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            HUB.unsubscribe(client)

    def _request_path(self) -> str:
        return unquote(urlparse(self.path).path)

    def do_GET(self) -> None:
        if not self._is_loopback_request() or not self._valid_host():
            self.send_json({"error": "Forbidden"}, 403)
            return
        path = self._request_path()
        if path == "/api/health":
            self.send_json({"ok": True, "version": VERSION, "bind": "127.0.0.1"})
        elif path == "/api/events":
            self.serve_events()
        elif path == "/api/sessions":
            self.send_json({"sessions": saved_rows(self.paths)})
        elif path.startswith("/api/session/"):
            thread_id = path[len("/api/session/") :]
            try:
                payload, status = hydrate_state(self.paths, thread_id)
            except ValueError:
                payload, status = {"error": "Invalid thread id.", "error_code": "invalid_id"}, 400
            self.send_json(payload, status)
        elif path == "/" or path.startswith("/session/"):
            self.send_html()
        else:
            self.send_json({"error": "Not found"}, 404)

    def do_POST(self) -> None:
        if not self._is_loopback_request() or not self._valid_host() or not self._valid_write_origin():
            self.send_json({"error": "Forbidden"}, 403)
            return
        path = self._request_path()
        if path == "/api/notify":
            payload = self.read_json()
            HUB.publish(payload or {"type": "state-changed"})
            self.send_json({"ok": True, "clients": HUB.count()})
            return
        if path.startswith("/api/session/") and path.endswith("/summary"):
            thread_id = path[len("/api/session/") : -len("/summary")].strip("/")
            try:
                state = load_state(self.paths, thread_id)
            except ValueError:
                self.send_json({"error": "Invalid thread id.", "error_code": "invalid_id"}, 400)
                return
            if not is_tracked(state):
                self.send_json({"error": "Saved thread not found.", "error_code": "not_tracked"}, 404)
                return
            with SUMMARY_LOCK:
                if thread_id in SUMMARIZING:
                    self.send_json({"ok": True, "status": "already-running"}, 202)
                    return
                SUMMARIZING.add(thread_id)
            state["summary_status"] = "running"
            state["last_error_code"] = None
            save_state(self.paths, thread_id, state)
            HUB.publish({"type": "summary-started", "thread_id": thread_id})
            threading.Thread(target=run_summary, args=(self.paths, thread_id), daemon=True).start()
            self.send_json({"ok": True, "status": "started"}, 202)
            return
        self.send_json({"error": "Not found"}, 404)

    def do_DELETE(self) -> None:
        if not self._is_loopback_request() or not self._valid_host() or not self._valid_write_origin():
            self.send_json({"error": "Forbidden"}, 403)
            return
        path = self._request_path()
        if not path.startswith("/api/session/"):
            self.send_json({"error": "Not found"}, 404)
            return
        thread_id = path[len("/api/session/") :]
        try:
            deleted = delete_state(self.paths, thread_id)
        except ValueError:
            self.send_json({"error": "Invalid thread id.", "error_code": "invalid_id"}, 400)
            return
        if not deleted:
            self.send_json({"error": "Saved thread not found.", "error_code": "not_tracked"}, 404)
            return
        HUB.publish({"type": "session-deleted", "thread_id": thread_id})
        self.send_json({"ok": True})


class LoopbackHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request: object, client_address: object) -> None:
        logger = configure_logging(ReaderHandler.paths, "codex_session_view.server")
        logger.debug("HTTP client disconnected request=%r client=%r", request, client_address)


def main() -> int:
    parser = argparse.ArgumentParser(prog="codex-session-view-server")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    ReaderHandler.paths = Paths.discover()
    ReaderHandler.paths.ensure_data_dirs()
    server = LoopbackHTTPServer(("127.0.0.1", args.port), ReaderHandler)
    print(f"Codex Session View {VERSION} listening on http://127.0.0.1:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
