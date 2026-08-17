from __future__ import annotations

import unittest
from pathlib import Path


class WebContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = (Path(__file__).parents[1] / "web" / "index.html").read_text(encoding="utf-8")

    def test_card_contract(self) -> None:
        self.assertIn("-webkit-line-clamp:2", self.source)
        self.assertNotIn("You asked", self.source)
        self.assertNotIn("Codex response", self.source)
        self.assertNotIn("turn-preview", self.source)
        self.assertIn("index===0?'open'", self.source)

    def test_safe_error_contract(self) -> None:
        self.assertIn("Summary update failed.", self.source)
        self.assertNotIn("state.last_error}", self.source)

    def test_markdown_and_diff_features(self) -> None:
        for value in ("renderMarkdown", "table-wrap", "task", "codeBlock", "Copy", "renderDiff", "Before", "After"):
            self.assertIn(value, self.source)


if __name__ == "__main__":
    unittest.main()
