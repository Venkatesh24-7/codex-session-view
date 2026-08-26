from __future__ import annotations

import hashlib
import tarfile
import tempfile
import unittest
from pathlib import Path

from codex_session_view.release import build_release


REPO = Path(__file__).parents[1]


class ReleaseTests(unittest.TestCase):
    def test_bootstrap_requires_https_validates_cleanup_and_checks_health(self) -> None:
        bootstrap = (REPO / "release" / "install.sh").read_text(encoding="utf-8")
        self.assertIn("github.com/Venkatesh24-7/codex-session-view/releases/download", bootstrap)
        self.assertIn('[[ "$base_url" != https://* ]]', bootstrap)
        self.assertIn('"$stage" == "$temp_root"/codex-session-view.*', bootstrap)
        self.assertIn('codex-session-view" status', bootstrap)

    def test_release_has_checksum_and_required_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            artifact, sums = build_release(REPO, Path(folder))
            expected = sums.read_text(encoding="utf-8").split()[0]
            self.assertEqual(expected, hashlib.sha256(artifact.read_bytes()).hexdigest())
            with tarfile.open(artifact, "r:gz") as archive:
                names = set(archive.getnames())
            root = "codex-session-view-1.0.5"
            for relative in ("VERSION", "app/codex_session_view/cli.py", "skill/SKILL.md", "web/index.html", "scripts/install-local.sh"):
                self.assertIn(f"{root}/{relative}", names)


if __name__ == "__main__":
    unittest.main()
