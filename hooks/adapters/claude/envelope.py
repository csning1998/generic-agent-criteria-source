"""PreToolUse envelope normalization and transcript reading helpers."""

from __future__ import annotations

import json
from pathlib import Path


SESSION_ID_KEY = "session_id"
TOOL_INPUT_KEY = "tool_input"


def load_transcript_events(transcript_path: str) -> list[dict]:
    """Load JSON objects from a Claude Code transcript file."""
    if not transcript_path:
        return []
    path = Path(transcript_path)
    if not path.is_file():
        return []
    events: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _extract_ask_tool_ids(events: list[dict]) -> set[str]:
    """Return tool_use ids produced by AskUserQuestion assistant blocks."""
    ids: set[str] = set()
    for event in events:
        if event.get("type") != "assistant":
            continue
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if (
                isinstance(block, dict)
                and block.get("type") == "tool_use"
                and block.get("name") == "AskUserQuestion"
                and isinstance(block.get("id"), str)
            ):
                ids.add(block["id"])
    return ids


def _extract_block_text(
    block: object, allowed_tool_ids: set[str] | None = None
) -> str:
    if not isinstance(block, dict):
        return ""
    if block.get("type") == "tool_result":
        if (
            allowed_tool_ids is not None
            and block.get("tool_use_id") not in allowed_tool_ids
        ):
            return ""
        inner = block.get("content")
        if isinstance(inner, str):
            return inner
        if isinstance(inner, list):
            return "".join(
                _extract_block_text(b, allowed_tool_ids) for b in inner
            )
        return ""
    text = block.get("text", "")
    return text if isinstance(text, str) else ""


def extract_latest_user_prompt(events: list[dict]) -> str:
    """Extract and aggregate all user-attributable text within the turn."""
    ask_ids = _extract_ask_tool_ids(events)
    buffer: list[str] = []
    for event in events:
        if event.get("type") != "user":
            continue
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            buffer = [content]
            continue
        if not isinstance(content, list):
            continue
        has_real_text = any(
            isinstance(b, dict) and b.get("type") != "tool_result"
            for b in content
        )
        piece = "".join(
            _extract_block_text(block, ask_ids) for block in content
        )
        buffer = [piece] if has_real_text else buffer + [piece]
    return "".join(buffer)


def normalize_payload(raw: dict) -> dict:
    """Map Claude and Cursor PreToolUse envelopes onto one field set."""
    tool_name = str(
        raw.get("tool_name") or raw.get("toolName") or raw.get("tool") or ""
    )
    session_id = str(
        raw.get(SESSION_ID_KEY)
        or raw.get("conversation_id")
        or raw.get("conversationId")
        or "unknown"
    )
    tool_input = raw.get(TOOL_INPUT_KEY) or raw.get("arguments") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    path = (
        tool_input.get("file_path")
        or tool_input.get("path")
        or tool_input.get("filePath")
        or ""
    )
    content = tool_input.get("content")
    if not isinstance(content, str):
        contents = tool_input.get("contents")
        content = contents if isinstance(contents, str) else ""
    command_text = tool_input.get("command") or raw.get("command") or ""
    normalized_input = dict(tool_input)
    if path:
        normalized_input["file_path"] = str(path)
    if content:
        normalized_input["content"] = content
    if isinstance(command_text, str) and command_text:
        normalized_input["command"] = command_text
    mapped = dict(raw)
    mapped["tool_name"] = tool_name
    mapped[SESSION_ID_KEY] = session_id
    mapped[TOOL_INPUT_KEY] = normalized_input
    return mapped
