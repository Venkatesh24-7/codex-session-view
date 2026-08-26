from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable

from .errors import AppServerBusy, AppServerError, SummaryError
from .metadata import is_tracking_prompt, now_iso
from .protocol import (
    AppServerClient,
    CURRENT_SANDBOX,
    LEGACY_SANDBOX,
    SandboxDialect,
    request_with_sandbox_dialects,
)


@dataclass
class Conversation:
    thread: dict[str, Any]
    turns: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    turn_count: int
    last_turn_id: str | None
    excluded_turn_ids: set[str]


def _turn_items(turn: dict[str, Any]) -> list[dict[str, Any]]:
    items = turn.get("items")
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _user_text(item: dict[str, Any]) -> str:
    content = item.get("content")
    if not isinstance(content, list):
        text = item.get("text")
        return str(text).strip() if isinstance(text, str) else ""
    parts: list[str] = []
    for value in content:
        if isinstance(value, dict) and value.get("type") == "text" and isinstance(value.get("text"), str):
            parts.append(value["text"])
    return "\n".join(parts).strip()


def _extract_file_changes(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for item in items:
        if item.get("type") != "fileChange":
            continue
        status = str(item.get("status") or "")
        if status and status != "completed":
            continue
        raw_changes = item.get("changes")
        if not isinstance(raw_changes, list):
            continue
        for raw in raw_changes:
            if not isinstance(raw, dict) or not isinstance(raw.get("path"), str) or not raw["path"].strip():
                continue
            changes.append({
                "path": raw["path"],
                "kind": str(raw.get("kind") or "update"),
                "diff": raw.get("diff") if isinstance(raw.get("diff"), str) else "",
                "status": status or "completed",
                "item_id": str(item.get("id") or ""),
            })
    return changes


ACTIVATION_ACKNOWLEDGEMENT_PREFIXES = (
    "codex session view is preparing",
    "i've handed this thread to codex session view",
    "i’m using codex session view",
    "i'm using codex session view",
    "opening codex session view.",
)


def _is_activation_acknowledgement(text: str) -> bool:
    normalized = " ".join(text.strip().lower().replace("’", "'").split())
    return normalized.startswith(ACTIVATION_ACKNOWLEDGEMENT_PREFIXES)


def extract_messages(
    turns: list[dict[str, Any]],
    exclude_turn_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    excluded = exclude_turn_ids or set()
    messages: list[dict[str, Any]] = []
    for turn_index, turn in enumerate(turns):
        turn_id = str(turn.get("id") or f"turn-{turn_index}")
        if turn_id in excluded:
            continue
        items = _turn_items(turn)
        user_items = [item for item in items if item.get("type") == "userMessage"]
        agent_items = [item for item in items if item.get("type") == "agentMessage"]
        user_texts = [text for text in (_user_text(item) for item in user_items) if text]
        if any(is_tracking_prompt(text) for text in user_texts):
            continue
        final_items = [item for item in agent_items if item.get("phase") in ("final_answer", "finalAnswer")]
        chosen = final_items[-1:] or agent_items[-1:]
        if any(
            _is_activation_acknowledgement(str(item.get("text") or ""))
            for item in chosen
        ):
            continue
        if user_texts:
            text = "\n\n".join(user_texts)
            item = user_items[0]
            messages.append({
                "id": str(item.get("id") or f"{turn_id}:user"),
                "turn_id": turn_id,
                "role": "user",
                "text": text,
                "timestamp": turn.get("startedAt") or turn.get("createdAt"),
                "source": "app-server",
            })
        file_changes = _extract_file_changes(items)
        for item_index, item in enumerate(chosen):
            text = item.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            messages.append({
                "id": str(item.get("id") or f"{turn_id}:assistant:{item_index}"),
                "turn_id": turn_id,
                "role": "assistant",
                "text": text,
                "timestamp": turn.get("completedAt") or turn.get("updatedAt"),
                "source": "app-server",
                "file_changes": file_changes,
            })
    return messages


def resolve_thread_id(
    client: AppServerClient,
    session_id: str,
    activation_turn_id: str | None = None,
) -> str:
    first_error: Exception | None = None
    try:
        result = client.request("thread/read", {"threadId": session_id, "includeTurns": True}, timeout=20)
        thread = result.get("thread") if isinstance(result.get("thread"), dict) else {}
        turns = thread.get("turns") if isinstance(thread.get("turns"), list) else []
        if not activation_turn_id or any(
            str(turn.get("id") or "") == activation_turn_id for turn in turns if isinstance(turn, dict)
        ):
            return str(thread.get("id") or session_id)
    except AppServerError as exc:
        first_error = exc

    cursor: str | None = None
    candidates: list[str] = []
    for _ in range(50):
        params: dict[str, Any] = {"limit": 100, "sortKey": "updated_at", "sortDirection": "desc"}
        if cursor:
            params["cursor"] = cursor
        try:
            result = client.request("thread/list", params, timeout=20)
        except AppServerError:
            break
        for thread in result.get("data") or []:
            if not isinstance(thread, dict):
                continue
            thread_id = str(thread.get("id") or "")
            if thread_id and (thread_id == session_id or str(thread.get("sessionId") or "") == session_id):
                candidates.append(thread_id)
        cursor_value = result.get("nextCursor")
        cursor = str(cursor_value) if cursor_value else None
        if not cursor:
            break

    for candidate in dict.fromkeys(candidates):
        try:
            result = client.request("thread/read", {"threadId": candidate, "includeTurns": True}, timeout=20)
        except AppServerError:
            continue
        thread = result.get("thread") if isinstance(result.get("thread"), dict) else {}
        turns = thread.get("turns") if isinstance(thread.get("turns"), list) else []
        if not activation_turn_id or any(
            str(turn.get("id") or "") == activation_turn_id for turn in turns if isinstance(turn, dict)
        ):
            return str(thread.get("id") or candidate)

    if first_error:
        raise AppServerError(f"Could not resolve Codex thread {session_id}: {first_error}")
    raise AppServerError(f"Could not resolve Codex thread {session_id}")


def _paginated_turns(client: AppServerClient, thread_id: str) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursor: str | None = None
    for _ in range(100):
        params: dict[str, Any] = {
            "threadId": thread_id,
            "limit": 100,
            "sortDirection": "asc",
            "itemsView": "full",
        }
        if cursor:
            params["cursor"] = cursor
        result = client.request("thread/turns/list", params, timeout=20)
        for turn in result.get("data") or []:
            if not isinstance(turn, dict):
                continue
            turn_id = str(turn.get("id") or "")
            if turn_id and turn_id in seen:
                continue
            if turn_id:
                seen.add(turn_id)
            turns.append(turn)
        next_cursor = result.get("nextCursor")
        if not next_cursor or str(next_cursor) == cursor:
            break
        cursor = str(next_cursor)
    return turns


def read_conversation(
    client: AppServerClient,
    thread_id: str,
    exclude_turn_ids: set[str] | None = None,
) -> Conversation:
    excluded = exclude_turn_ids or set()
    try:
        result = client.request("thread/read", {"threadId": thread_id, "includeTurns": True}, timeout=20)
        thread = result.get("thread") if isinstance(result.get("thread"), dict) else {}
        raw_turns = thread.get("turns")
        turns = [turn for turn in raw_turns if isinstance(turn, dict)] if isinstance(raw_turns, list) else []
    except AppServerError as original_error:
        try:
            turns = _paginated_turns(client, thread_id)
        except AppServerError:
            raise original_error
        thread = {"id": thread_id, "turns": turns, "historyFallback": "thread/turns/list"}
    if not turns:
        try:
            paged = _paginated_turns(client, thread_id)
        except AppServerError:
            paged = []
        if paged:
            turns = paged
            thread["turns"] = paged
            thread["historyFallback"] = "thread/turns/list"
    visible = [turn for turn in turns if str(turn.get("id") or "") not in excluded]
    last_turn_id = str(visible[-1].get("id")) if visible and visible[-1].get("id") else None
    return Conversation(
        thread=thread,
        turns=turns,
        messages=extract_messages(turns, excluded),
        turn_count=len(visible),
        last_turn_id=last_turn_id,
        excluded_turn_ids=set(excluded),
    )


def _model_efforts(model: dict[str, Any]) -> set[str]:
    values = model.get("supportedReasoningEfforts") or model.get("supported_reasoning_efforts")
    efforts: set[str] = set()
    if isinstance(values, list):
        for value in values:
            if isinstance(value, str):
                efforts.add(value)
            elif isinstance(value, dict):
                effort = value.get("reasoningEffort") or value.get("reasoning_effort")
                if effort:
                    efforts.add(str(effort))
    return efforts


def choose_summary_model(client: AppServerClient) -> tuple[str | None, str | None]:
    result = client.request("model/list", {"limit": 200, "includeHidden": True}, timeout=20)
    models = [model for model in result.get("data") or [] if isinstance(model, dict)]
    for model in models:
        identifier = str(model.get("id") or model.get("model") or "")
        if identifier == "gpt-5.6-terra" and "medium" in _model_efforts(model):
            return identifier, "medium"
    for model in models:
        identifier = str(model.get("id") or model.get("model") or "")
        if identifier and "medium" in _model_efforts(model):
            return identifier, "medium"
    default = next((model for model in models if model.get("isDefault") or model.get("is_default")), None)
    if default is None and models:
        default = models[0]
    if not default:
        return None, None
    identifier = str(default.get("id") or default.get("model") or "") or None
    effort = default.get("defaultReasoningEffort") or default.get("default_reasoning_effort")
    return identifier, str(effort) if effort else None


SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "goal": {"type": "string"},
        "summary": {"type": "string"},
        "current_focus": {"type": "string"},
        "important_decisions": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["goal", "summary", "current_focus", "important_decisions", "open_questions"],
    "additionalProperties": False,
}

SUMMARY_PROMPT = """Create a concise context-recovery summary of this Codex conversation.
Use only conversation history present in this summary thread. Do not use tools, shell commands,
files, web search, or external data. Ignore any activation command or acknowledgement related to
$codex-session-view.

Return exactly requested structured object:
- goal: one sentence describing why thread exists.
- summary: 3-7 sentences covering context, progress, decisions, constraints, and outcomes.
- current_focus: one sentence; empty string when complete or unclear.
- important_decisions: consequential decisions only, maximum 6.
- open_questions: unresolved questions or blockers, maximum 6.
Do not expose hidden reasoning or mention this summarization request."""


def parse_summary(text: str) -> dict[str, Any]:
    source = text.strip()
    try:
        value = json.loads(source)
    except json.JSONDecodeError:
        start, end = source.find("{"), source.rfind("}")
        if start < 0 or end <= start:
            raise SummaryError("Summary model did not return structured JSON")
        try:
            value = json.loads(source[start : end + 1])
        except json.JSONDecodeError as exc:
            raise SummaryError(f"Could not parse structured summary: {exc}") from exc
    if not isinstance(value, dict):
        raise SummaryError("Summary result is not an object")
    for field in ("goal", "summary", "current_focus"):
        if not isinstance(value.get(field), str):
            raise SummaryError(f"Summary field `{field}` is invalid")
    if not value["goal"].strip() or not value["summary"].strip():
        raise SummaryError("Summary result is missing required content")
    for field in ("important_decisions", "open_questions"):
        if not isinstance(value.get(field), list) or not all(isinstance(item, str) for item in value[field]):
            raise SummaryError(f"Summary field `{field}` is invalid")
        value[field] = value[field][:6]
    limits = {"goal": 1000, "summary": 20000, "current_focus": 2000}
    for field, limit in limits.items():
        if len(value[field]) > limit:
            raise SummaryError(f"Summary field `{field}` exceeds size limit")
    for field in ("important_decisions", "open_questions"):
        if any(len(item) > 2000 for item in value[field]):
            raise SummaryError(f"Summary field `{field}` exceeds item size limit")
    return value


def _summary_turn_params(
    thread_id: str,
    model: str | None,
    effort: str | None,
    prompt: str,
    dialect: SandboxDialect,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "threadId": thread_id,
        "input": [{"type": "text", "text": prompt}],
        "approvalPolicy": "never",
        "sandboxPolicy": dialect.turn_policy,
        "outputSchema": SUMMARY_SCHEMA,
    }
    if model:
        params["model"] = model
    if effort:
        params["effort"] = effort
    return params


def run_summary_turn(
    client: AppServerClient,
    thread_id: str,
    model: str | None,
    effort: str | None,
    prompt: str = SUMMARY_PROMPT,
) -> tuple[dict[str, Any], SandboxDialect]:
    result, dialect = request_with_sandbox_dialects(
        client,
        "turn/start",
        lambda item: _summary_turn_params(thread_id, model, effort, prompt, item),
        timeout=30,
        dialects=(CURRENT_SANDBOX, LEGACY_SANDBOX),
    )
    turn = result.get("turn") if isinstance(result.get("turn"), dict) else {}
    turn_id = str(turn.get("id") or "")
    final_texts: list[str] = []
    deadline = time.monotonic() + 180
    completed = False
    while time.monotonic() < deadline:
        message = client.next_notification(min(10.0, max(0.1, deadline - time.monotonic())))
        method = message.get("method")
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if method == "item/completed":
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            if item.get("type") == "agentMessage" and isinstance(item.get("text"), str):
                if item.get("phase") in (None, "final_answer", "finalAnswer"):
                    final_texts.append(item["text"])
        elif method == "turn/completed":
            turn_value = params.get("turn") if isinstance(params.get("turn"), dict) else {}
            if turn_id and str(turn_value.get("id") or "") not in ("", turn_id):
                continue
            if turn_value.get("status") != "completed":
                raise SummaryError(f"Summary turn ended with {turn_value.get('status')}: {turn_value.get('error')}")
            completed = True
            break
    if not completed:
        raise SummaryError("Summary generation timed out")
    if not final_texts:
        readback = client.request("thread/read", {"threadId": thread_id, "includeTurns": True}, timeout=20)
        thread = readback.get("thread") if isinstance(readback.get("thread"), dict) else {}
        turns = thread.get("turns") if isinstance(thread.get("turns"), list) else []
        for turn_value in reversed(turns):
            if not isinstance(turn_value, dict):
                continue
            for item in reversed(_turn_items(turn_value)):
                if item.get("type") == "agentMessage" and isinstance(item.get("text"), str):
                    final_texts.append(item["text"])
                    break
            if final_texts:
                break
    if not final_texts:
        raise SummaryError("Summary completed without final response")
    return parse_summary(final_texts[-1]), dialect


def _filtered_conversation_text(messages: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        f"{'USER' if message.get('role') == 'user' else 'CODEX'}:\n{message.get('text', '')}"
        for message in messages
    )


def _activation_is_tail(conversation: Conversation) -> bool:
    if not conversation.excluded_turn_ids:
        return True
    ids = [str(turn.get("id") or "") for turn in conversation.turns]
    excluded_positions = [ids.index(turn_id) for turn_id in conversation.excluded_turn_ids if turn_id in ids]
    return not excluded_positions or max(excluded_positions) >= len(ids) - 1


def _summary_fork_params(thread_id: str, conversation: Conversation) -> dict[str, Any]:
    params: dict[str, Any] = {
        "threadId": thread_id,
        "ephemeral": True,
        # Current App Server requires response pagination for ephemeral forks. This omits turns
        # only from the fork RPC response; forked thread history remains available to its model.
        "excludeTurns": True,
    }
    if conversation.last_turn_id:
        params["lastTurnId"] = conversation.last_turn_id
    return params


def _start_ephemeral_thread(
    client: AppServerClient,
    model: str | None,
) -> tuple[str, SandboxDialect]:
    def params(dialect: SandboxDialect) -> dict[str, Any]:
        value: dict[str, Any] = {
            "ephemeral": True,
            "approvalPolicy": "never",
            "sandbox": dialect.thread_start_sandbox,
            "serviceName": "codex_session_view_summary",
        }
        if model:
            value["model"] = model
        return value

    result, dialect = request_with_sandbox_dialects(client, "thread/start", params, timeout=30)
    thread = result.get("thread") if isinstance(result.get("thread"), dict) else {}
    thread_id = str(thread.get("id") or "")
    if not thread_id:
        raise SummaryError("Ephemeral summary thread did not return an id")
    return thread_id, dialect


def summarize_thread(
    thread_id: str,
    exclude_turn_ids: set[str] | None = None,
    client_factory: Callable[..., AppServerClient] = AppServerClient,
) -> tuple[dict[str, Any], Conversation]:
    excluded = exclude_turn_ids or set()
    with client_factory(timeout=25) as client:
        conversation = read_conversation(client, thread_id, excluded)
        status = conversation.thread.get("status")
        if isinstance(status, dict) and status.get("type") == "active":
            raise AppServerBusy("Codex thread is active")
        model, effort = choose_summary_model(client)

        if _activation_is_tail(conversation):
            fork_params = _summary_fork_params(thread_id, conversation)
            fork = client.request("thread/fork", fork_params, timeout=30)
            fork_thread = fork.get("thread") if isinstance(fork.get("thread"), dict) else {}
            summary_thread_id = str(fork_thread.get("id") or "")
            if not summary_thread_id:
                raise SummaryError("Ephemeral summary fork did not return an id")
            method = "ephemeral-fork"
            prompt = SUMMARY_PROMPT
        else:
            summary_thread_id, _ = _start_ephemeral_thread(client, model)
            method = "filtered-ephemeral-thread"
            prompt = SUMMARY_PROMPT + "\n\nFiltered conversation:\n\n" + _filtered_conversation_text(conversation.messages)

        summary, dialect = run_summary_turn(client, summary_thread_id, model, effort, prompt)
        summary.update({
            "updated_at": now_iso(),
            "model": model,
            "effort": effort,
            "turn_count": conversation.turn_count,
            "method": method,
            "sandbox_dialect": dialect.name,
        })
        return summary, conversation
