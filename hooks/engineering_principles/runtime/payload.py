"""Extract hook event fields from a JSON payload."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from engineering_principles.runtime.config import OLD_TEXT_MAX_BYTES
from engineering_principles.runtime.transcript import COMMAND_EXIT_RE
from engineering_principles.runtime.transcript import USER_REQUEST_RE
from engineering_principles.runtime.transcript import (
    extract_latest_user_request,
)
from engineering_principles.runtime.transcript import extract_prompt_text
from engineering_principles.runtime.transcript import (
    load_command_execution_outcome as _load_command_outcome_from_transcript,
)
from engineering_principles.runtime.transcript import (
    load_latest_user_request_record,
)


__all__ = [
    "COMMAND_EXIT_RE",
    "USER_REQUEST_RE",
    "extract_chunk_edit_pairs",
    "extract_command",
    "extract_file_path",
    "extract_latest_user_request",
    "extract_new_text",
    "extract_prompt_text",
    "extract_tool_edit_pairs",
    "extract_tool_input",
    "find_content_edit_pair",
    "find_single_edit_pair",
    "load_command_execution_outcome",
    "load_latest_user_request_record",
    "load_old_text",
    "normalize_event",
    "normalize_tool",
]


def normalize_event(payload: dict[str, Any]) -> str:
    """Return a lowercase event name with non-letters stripped."""
    raw = (
        os.environ.get("GROK_HOOK_EVENT")
        or payload.get("hookEventName")
        or payload.get("hook_event_name")
        or ""
    )
    return re.sub(r"[^a-z]", "", str(raw).lower())


def normalize_tool(payload: dict[str, Any]) -> str:
    """Return a lowercase tool name with non-letters stripped."""
    tool_call = payload.get("toolCall")
    raw = (
        payload.get("toolName")
        or payload.get("tool_name")
        or (tool_call.get("name") if isinstance(tool_call, dict) else "")
        or ""
    )
    return re.sub(r"[^a-z]", "", str(raw).lower())


def extract_tool_input(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the tool input object, or an empty dict."""
    tool_call = payload.get("toolCall")
    value = (
        payload.get("toolInput")
        or payload.get("tool_input")
        or (tool_call.get("args") if isinstance(tool_call, dict) else {})
        or {}
    )
    return value if isinstance(value, dict) else {}


def extract_file_path(tool_input_data: dict[str, Any]) -> str:
    """Return the target path from a tool input object."""
    for key in (
        "file_path",
        "target_file",
        "path",
        "notebook_path",
        "TargetFile",
        "AbsolutePath",
        "Path",
    ):
        value = tool_input_data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def extract_new_text(tool_input_data: dict[str, Any]) -> str:
    """Return concatenated text that the tool is about to write."""
    chunks: list[str] = []
    for key in (
        "content",
        "contents",
        "new_string",
        "command",
        "CodeContent",
        "ReplacementContent",
        "Content",
        "Replacement",
    ):
        value = tool_input_data.get(key)
        if isinstance(value, str):
            chunks.append(value)
    chunks_list = tool_input_data.get("ReplacementChunks")
    if isinstance(chunks_list, list):
        for chunk in chunks_list:
            if isinstance(chunk, dict):
                repl = chunk.get("ReplacementContent")
                if isinstance(repl, str):
                    chunks.append(repl)
    return "\n".join(chunks)


def _extract_replacement_chunks_old_text(
    tool_input_data: dict[str, Any],
) -> str:
    """Extract prior text from TargetContent in ReplacementChunks."""
    chunks_list = tool_input_data.get("ReplacementChunks")
    if not isinstance(chunks_list, list):
        return ""
    old_chunks = [
        chunk["TargetContent"]
        for chunk in chunks_list
        if isinstance(chunk, dict)
        and isinstance(chunk.get("TargetContent"), str)
    ]
    return "\n".join(old_chunks)


def _load_file_within_limit(path: str) -> str:
    """Read existing file text if within OLD_TEXT_MAX_BYTES."""
    if not path:
        return ""
    candidate = Path(path).expanduser()
    try:
        if not candidate.is_file():
            return ""
        if candidate.stat().st_size > OLD_TEXT_MAX_BYTES:
            return ""
        return candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def load_old_text(tool_input_data: dict[str, Any], path: str) -> str:
    """Return prior file text, or empty when missing or oversized."""
    for key in ("old_string", "TargetContent", "Target"):
        value = tool_input_data.get(key)
        if isinstance(value, str) and value:
            return value
    chunks_text = _extract_replacement_chunks_old_text(tool_input_data)
    if chunks_text:
        return chunks_text
    return _load_file_within_limit(path)


def extract_command(tool_input_data: dict[str, Any]) -> str:
    """Return a shell command string from tool input aliases."""
    for key in (
        "command",
        "cmd",
        "shell_command",
        "script",
        "CommandLine",
    ):
        value = tool_input_data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def load_command_execution_outcome(
    payload: dict[str, Any],
) -> tuple[bool | None, str]:
    """Return (has_error, output_text) from payload, steps dir, or logs."""
    return _load_command_outcome_from_transcript(
        payload, extract_tool_input(payload)
    )


def extract_chunk_edit_pairs(chunks: list[Any]) -> list[tuple[str, str]]:
    """Extract (before, after) pairs from multi-replace chunks."""
    pairs: list[tuple[str, str]] = []
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        old = chunk.get("TargetContent") or chunk.get("old_string") or ""
        new = chunk.get("ReplacementContent") or chunk.get("new_string") or ""
        if isinstance(old, str) and isinstance(new, str):
            pairs.append((old, new))
    return pairs


def find_single_edit_pair(
    tool_input_data: dict[str, Any],
) -> tuple[str, str] | None:
    """Return a single (before, after) pair from block-edit keys."""
    for old_key, new_key in (
        ("old_string", "new_string"),
        ("TargetContent", "ReplacementContent"),
        ("Target", "Replacement"),
    ):
        old_val = tool_input_data.get(old_key)
        new_val = tool_input_data.get(new_key)
        if isinstance(old_val, str) or isinstance(new_val, str):
            return (
                old_val if isinstance(old_val, str) else "",
                new_val if isinstance(new_val, str) else "",
            )
    return None


def find_content_edit_pair(
    tool_input_data: dict[str, Any],
    before_fallback: str,
) -> tuple[str, str] | None:
    """Return a (before, after) pair from whole-file content keys."""
    for content_key in ("content", "contents", "CodeContent", "Content"):
        val = tool_input_data.get(content_key)
        if isinstance(val, str):
            prior = "" if tool_input_data.get("Append") else before_fallback
            return prior, val
    return None


def extract_tool_edit_pairs(
    tool_input_data: dict[str, Any],
    *,
    before_fallback: str = "",
) -> list[tuple[str, str]]:
    """Extract (before, after) text pairs from a mutating tool payload."""
    chunks = tool_input_data.get("ReplacementChunks")
    if isinstance(chunks, list):
        return extract_chunk_edit_pairs(chunks)
    single = find_single_edit_pair(tool_input_data)
    if single is not None:
        return [single]
    content = find_content_edit_pair(tool_input_data, before_fallback)
    return [content] if content is not None else []
