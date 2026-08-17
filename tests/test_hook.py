from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from codex_session_view.hook import process_event
from codex_session_view.metadata import load_state
from test_metadata import test_paths


class HookTests(unittest.TestCase):
    def test_ordinary_untracked_prompt_is_noop(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch("codex_session_view.hook._spawn_worker") as spawn:
            paths = test_paths(Path(folder))
            process_event({"hook_event_name": "UserPromptSubmit", "session_id": "thread-1", "prompt": "hello"}, paths)
            self.assertFalse(paths.tracked.exists() and list(paths.tracked.iterdir()))
            spawn.assert_not_called()

    def test_activation_marks_exact_turn_then_stop_launches(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch("codex_session_view.hook._spawn_worker") as spawn:
            paths = test_paths(Path(folder))
            process_event({
                "hook_event_name": "UserPromptSubmit",
                "session_id": "thread-1",
                "turn_id": "turn-activation",
                "prompt": "$codex-session-view",
                "cwd": "/workspace/repo",
            }, paths)
            state = load_state(paths, "thread-1")
            self.assertTrue(state["tracking_explicit"])
            self.assertEqual(state["activation_turn_id"], "turn-activation")
            process_event({
                "hook_event_name": "Stop",
                "session_id": "thread-1",
                "turn_id": "turn-activation",
            }, paths)
            spawn.assert_called_once_with(paths, "activate", "--thread-id", "thread-1")


if __name__ == "__main__":
    unittest.main()
