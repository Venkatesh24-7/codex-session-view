from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from codex_session_view.metadata import (
    activation_turn_id,
    delete_state,
    is_tracking_prompt,
    load_state,
    safe_id,
    save_state,
)
from codex_session_view.paths import Paths


def test_paths(root: Path) -> Paths:
    data = root / "data"
    skill_root = root / ".agents" / "skills"
    return Paths(
        home=root,
        data=data,
        tracked=data / "tracked",
        legacy=data / "legacy",
        logs=data / "logs",
        backups=data / "backups",
        pid=data / "server.pid",
        server_log=data / "logs" / "server.log",
        skill_root=skill_root,
        skill=skill_root / "codex-session-view",
        hooks=root / ".codex" / "hooks.json",
    )


class MetadataTests(unittest.TestCase):
    def test_atomic_state_is_private_and_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            save_state(paths, "thread-123", {
                "tracking_explicit": True,
                "session_id": "old",
                "transcript_path": "/private/conversation.jsonl",
                "last_error": "raw RPC details",
                "messages": [{"text": "must not persist"}],
            })
            path = paths.tracked / "thread-123.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(value["thread_id"], "thread-123")
            self.assertNotIn("session_id", value)
            self.assertNotIn("transcript_path", value)
            self.assertNotIn("last_error", value)
            self.assertNotIn("messages", value)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_legacy_activation_alias_migrates(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            save_state(paths, "thread-1", {"tracking_explicit": True, "tracking_turn_id": "turn-a"})
            state = load_state(paths, "thread-1")
            self.assertEqual(activation_turn_id(state), "turn-a")
            self.assertNotIn("tracking_turn_id", state)

    def test_thread_id_must_not_alias_another_path(self) -> None:
        for value in ("../thread", "a/b", "", "thread.id"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                safe_id(value)

    def test_delete_only_removes_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            save_state(paths, "thread-1", {"tracking_explicit": True})
            self.assertTrue(delete_state(paths, "thread-1"))
            self.assertFalse(delete_state(paths, "thread-1"))

    def test_tracking_prompt_is_explicit(self) -> None:
        self.assertTrue(is_tracking_prompt("$codex-session-view"))
        self.assertTrue(is_tracking_prompt("$codex-session-view now"))
        self.assertFalse(is_tracking_prompt("please use codex-session-view"))


if __name__ == "__main__":
    unittest.main()
