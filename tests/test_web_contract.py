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

    def test_saved_threads_use_searchable_sidebar(self) -> None:
        for value in ('<aside id="sidebar"', 'id="savedSearch"', 'class="saved-list"', "sidebar-open"):
            self.assertIn(value, self.source)
        self.assertNotIn("<dialog", self.source)
        self.assertNotIn("showModal", self.source)

    def test_request_and_summary_layout_contract(self) -> None:
        self.assertIn('class="request-label">Request', self.source)
        self.assertIn("renderMarkdown(turn.user.text)", self.source)
        self.assertIn("summary-action", self.source)
        self.assertIn("align-self:start", self.source)

    def test_conversation_is_primary_and_summary_is_progressive(self) -> None:
        self.assertIn("Readable Codex thread", self.source)
        self.assertIn("Rich responses and turn-level code changes", self.source)
        self.assertIn("Summarizing this chat in the background", self.source)
        self.assertIn("The readable conversation and code changes do not wait", self.source)
        self.assertIn('<details class="summary"', self.source)
        self.assertIn("summaryBusy||summaryFailed?'open':''", self.source)


if __name__ == "__main__":
    unittest.main()
