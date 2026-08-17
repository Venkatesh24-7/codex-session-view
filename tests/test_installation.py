from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from codex_session_view.installation import _copy_release, install, migrate_metadata, uninstall
from codex_session_view.metadata import save_state
from test_metadata import test_paths


REPO = Path(__file__).parents[1]


class InstallationTests(unittest.TestCase):
    def test_installed_release_is_immutable_but_identical_reinstall_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source"
            for directory in ("app", "web", "skill", "scripts"):
                (source / directory).mkdir(parents=True)
                (source / directory / "content.txt").write_text(directory, encoding="utf-8")
            shutil.copy2(REPO / "VERSION", source / "VERSION")
            destination = root / "releases" / "1.0.0"

            _copy_release(source, destination)
            _copy_release(source, destination)
            (source / "app" / "content.txt").write_text("changed", encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "immutable release"):
                _copy_release(source, destination)

    def test_migration_keeps_explicit_metadata_and_quarantines_automatic_state(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            paths.tracked.mkdir(parents=True)
            (paths.tracked / "explicit.json").write_text(json.dumps({
                "session_id": "thread-1",
                "tracking_explicit": True,
                "transcript_path": "/private/thread.jsonl",
                "messages": [{"text": "do not copy"}],
                "summary": {"goal": "keep"},
            }), encoding="utf-8")
            (paths.tracked / "automatic.json").write_text(json.dumps({
                "session_id": "thread-2",
                "messages": [{"text": "legacy"}],
            }), encoding="utf-8")

            migrate_metadata(paths)

            kept = json.loads((paths.tracked / "thread-1.json").read_text(encoding="utf-8"))
            self.assertEqual(kept["summary"]["goal"], "keep")
            self.assertNotIn("messages", kept)
            self.assertNotIn("transcript_path", kept)
            self.assertFalse((paths.tracked / "automatic.json").exists())
            self.assertTrue(any(paths.legacy.iterdir()))

    def test_invalid_hooks_abort_before_any_install_change(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            paths.hooks.parent.mkdir(parents=True)
            paths.hooks.write_text("{broken", encoding="utf-8")
            existing = paths.skill
            existing.mkdir(parents=True)
            (existing / "SKILL.md").write_text("---\nname: codex-session-view\n---\nold", encoding="utf-8")

            with self.assertRaises(RuntimeError):
                install(REPO, paths)

            self.assertIn("old", (existing / "SKILL.md").read_text(encoding="utf-8"))
            self.assertFalse((paths.data / "current").exists())

    def test_install_preserves_unrelated_hooks_and_enforces_one_skill(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            paths.hooks.parent.mkdir(parents=True)
            paths.hooks.write_text(json.dumps({
                "hooks": {
                    "Stop": [{"hooks": [{"type": "command", "command": "unrelated-tool"}]}],
                },
                "custom": True,
            }), encoding="utf-8")
            duplicate = paths.skill_root / "old-copy"
            duplicate.mkdir(parents=True)
            (duplicate / "SKILL.md").write_text("---\nname: codex-session-view\n---\n", encoding="utf-8")

            install(REPO, paths)

            self.assertTrue((paths.data / "current").is_symlink())
            self.assertTrue((paths.data / "current" / "scripts" / "install-local.sh").is_file())
            self.assertTrue((paths.skill / "SKILL.md").is_file())
            copies = [path for path in paths.skill_root.iterdir() if (path / "SKILL.md").is_file()]
            self.assertEqual(copies, [paths.skill])
            hooks = json.loads(paths.hooks.read_text(encoding="utf-8"))
            self.assertTrue(hooks["custom"])
            commands = [
                handler["command"]
                for group in hooks["hooks"]["Stop"]
                for handler in group.get("hooks", [])
            ]
            self.assertIn("unrelated-tool", commands)
            self.assertTrue(any("codex-session-view/scripts/hook.py" in value for value in commands))
            self.assertTrue((paths.home / ".local" / "bin" / "codex-session-view").is_file())
            self.assertTrue(any((paths.backups / "skills").iterdir()))

    def test_uninstall_preserves_tracked_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            paths = test_paths(Path(folder))
            install(REPO, paths)
            save_state(paths, "thread-1", {"tracking_explicit": True, "summary": {"goal": "keep"}})

            uninstall(paths)

            self.assertTrue((paths.tracked / "thread-1.json").is_file())
            self.assertFalse(paths.skill.exists())
            self.assertFalse((paths.home / ".local" / "bin" / "codex-session-view").exists())
            self.assertFalse((paths.data / "current").exists())
            hooks = json.loads(paths.hooks.read_text(encoding="utf-8"))
            all_commands = json.dumps(hooks)
            self.assertNotIn("codex-session-view/scripts/hook.py", all_commands)


if __name__ == "__main__":
    unittest.main()
