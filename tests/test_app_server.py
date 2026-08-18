from __future__ import annotations

import unittest
import json
from pathlib import Path

from codex_session_view.app_server import (
    _activation_is_tail,
    _summary_fork_params,
    choose_summary_model,
    extract_messages,
    parse_summary,
    Conversation,
)
from codex_session_view.errors import AppServerError, SummaryError
from codex_session_view.protocol import request_with_sandbox_dialects


def user_item(text: str) -> dict:
    return {"id": "u", "type": "userMessage", "content": [{"type": "text", "text": text}]}


class FakeClient:
    def __init__(self, responses: list[object]):
        self.responses = list(responses)
        self.params: list[dict] = []

    def request(self, _method: str, params: dict, timeout: float) -> dict:
        self.params.append(params)
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class AppServerTests(unittest.TestCase):
    def test_sanitized_thread_fixture_contract(self) -> None:
        fixture = json.loads(
            (Path(__file__).parent / "fixtures" / "app_server" / "thread_read.json").read_text(encoding="utf-8")
        )
        turns = fixture["thread"]["turns"]
        messages = extract_messages(turns, {"turn_activation"})
        self.assertEqual([message["text"] for message in messages], ["Update parser", "Parser updated."])

    def test_activation_turn_and_acknowledgement_are_excluded(self) -> None:
        turns = [
            {
                "id": "normal",
                "items": [
                    user_item("Fix bug"),
                    {"id": "a", "type": "agentMessage", "phase": "final_answer", "text": "Fixed"},
                    {
                        "id": "fc",
                        "type": "fileChange",
                        "status": "completed",
                        "changes": [{"path": "app.py", "kind": "update", "diff": "@@ -1 +1 @@\n-old\n+new"}],
                    },
                ],
            },
            {
                "id": "activation",
                "items": [
                    user_item("$codex-session-view"),
                    {"id": "ack", "type": "agentMessage", "phase": "final_answer", "text": "Preparing"},
                ],
            },
        ]
        messages = extract_messages(turns, {"activation"})
        self.assertEqual([item["text"] for item in messages], ["Fix bug", "Fixed"])
        self.assertEqual(messages[1]["file_changes"][0]["path"], "app.py")

    def test_activation_content_excludes_whole_turn_without_metadata(self) -> None:
        turns = [{
            "id": "activation",
            "items": [
                user_item("$codex-session-view"),
                {"type": "agentMessage", "phase": "final_answer", "text": "Preparing reader"},
            ],
        }]
        self.assertEqual(extract_messages(turns), [])

    def test_activation_acknowledgement_excludes_misaligned_app_server_turn(self) -> None:
        turns = [{
            "id": "previous-turn-id",
            "items": [
                user_item("what are you doing now"),
                {
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": "I’ve handed this thread to Codex Session View. Its local reader is preparing a summary.",
                },
            ],
        }]
        self.assertEqual(extract_messages(turns, {"different-hook-turn-id"}), [])

    def test_normal_product_discussion_is_not_mistaken_for_activation(self) -> None:
        turns = [{
            "id": "normal",
            "items": [
                user_item("What is this product?"),
                {
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": "Codex Session View renders long responses and code changes clearly.",
                },
            ],
        }]
        self.assertEqual(len(extract_messages(turns)), 2)

    def test_multiple_user_items_form_one_turn_card(self) -> None:
        turns = [{
            "id": "turn-1",
            "items": [
                user_item("First part"),
                {"type": "userMessage", "content": [{"type": "text", "text": "Second part"}]},
                {"type": "agentMessage", "phase": "final_answer", "text": "Answer"},
            ],
        }]
        messages = extract_messages(turns)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["text"], "First part\n\nSecond part")

    def test_activation_middle_requires_filtered_ephemeral_thread(self) -> None:
        conversation = Conversation(
            thread={},
            turns=[{"id": "before"}, {"id": "activation"}, {"id": "after"}],
            messages=[],
            turn_count=2,
            last_turn_id="after",
            excluded_turn_ids={"activation"},
        )
        self.assertFalse(_activation_is_tail(conversation))

    def test_ephemeral_fork_uses_paginated_response_without_losing_history(self) -> None:
        conversation = Conversation(
            thread={},
            turns=[{"id": "before"}],
            messages=[],
            turn_count=1,
            last_turn_id="before",
            excluded_turn_ids=set(),
        )
        self.assertEqual(_summary_fork_params("thread-1", conversation), {
            "threadId": "thread-1",
            "ephemeral": True,
            "excludeTurns": True,
            "lastTurnId": "before",
        })

    def test_model_selection_prefers_terra_medium(self) -> None:
        client = FakeClient([{"data": [
            {"id": "other", "supportedReasoningEfforts": ["medium"]},
            {"id": "gpt-5.6-terra", "supportedReasoningEfforts": [{"reasoningEffort": "medium"}]},
        ]}])
        self.assertEqual(choose_summary_model(client), ("gpt-5.6-terra", "medium"))

    def test_sandbox_schema_fallback_is_narrow(self) -> None:
        client = FakeClient([
            AppServerError("unknown variant `read-only`, expected `readOnly`"),
            {"turn": {"id": "turn-1"}},
        ])
        result, dialect = request_with_sandbox_dialects(
            client,
            "turn/start",
            lambda item: {"sandboxPolicy": item.turn_policy},
            timeout=1,
        )
        self.assertEqual(result["turn"]["id"], "turn-1")
        self.assertEqual(dialect.name, "current-camel")
        self.assertEqual(client.params[0]["sandboxPolicy"]["type"], "read-only")
        self.assertEqual(client.params[1]["sandboxPolicy"]["type"], "readOnly")

    def test_non_schema_error_is_not_retried(self) -> None:
        client = FakeClient([AppServerError("authentication required"), {}])
        with self.assertRaises(AppServerError):
            request_with_sandbox_dialects(client, "turn/start", lambda item: {}, timeout=1)
        self.assertEqual(len(client.params), 1)

    def test_summary_validation(self) -> None:
        value = parse_summary('{"goal":"g","summary":"s","current_focus":"","important_decisions":[],"open_questions":[]}')
        self.assertEqual(value["goal"], "g")
        with self.assertRaises(SummaryError):
            parse_summary("not json")


if __name__ == "__main__":
    unittest.main()
