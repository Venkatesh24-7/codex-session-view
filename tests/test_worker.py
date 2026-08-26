from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from codex_session_view.metadata import save_state
from codex_session_view.worker import activate
from test_metadata import test_paths


class WorkerActivationTests(unittest.TestCase):
    def test_reader_opens_before_initial_summary(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            save_state(paths, "thread-1", {"tracking_explicit": True})
            events: list[str] = []

            with (
                patch("codex_session_view.worker.ensure_server", side_effect=lambda: events.append("server")),
                patch("codex_session_view.worker.webbrowser.open_new_tab", side_effect=lambda _url: events.append("browser")),
                patch("codex_session_view.worker.notify", side_effect=lambda event, _thread: events.append(event)),
                patch("codex_session_view.worker.update_summary", side_effect=lambda _paths, _thread: events.append("summary")),
            ):
                result = activate(paths, "thread-1")

            self.assertEqual(result, 0)
            self.assertEqual(events, ["server", "browser", "tracking-opened", "summary"])

    def test_initial_summary_failure_does_not_prevent_reader_opening(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            save_state(paths, "thread-1", {"tracking_explicit": True})

            with (
                patch("codex_session_view.worker.ensure_server"),
                patch("codex_session_view.worker.webbrowser.open_new_tab") as browser,
                patch("codex_session_view.worker.notify"),
                patch("codex_session_view.worker.update_summary", side_effect=RuntimeError("failed")),
                patch("codex_session_view.worker.record_summary_error") as record_error,
            ):
                result = activate(paths, "thread-1")

            self.assertEqual(result, 0)
            browser.assert_called_once()
            record_error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
