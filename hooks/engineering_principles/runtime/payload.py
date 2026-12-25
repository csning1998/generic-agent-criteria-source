"""Extract hook event fields from a JSON payload."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from engineering_principles.runtime.config import OLD_TEXT_MAX_BYTES


COMMAND_EXIT_RE = re.compile(r"Command exited with code (\d+)\.")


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


USER_REQUEST_RE = re.compile(
    r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.DOTALL | re.IGNORECASE
)


def extract_prompt_text(payload: dict[str, Any]) -> str:
    """Return the owner prompt text when present."""
    for key in (
        "prompt",
        "userPrompt",
        "user_prompt",
        "text",
        "lastUserInput",
        "last_user_input",
    ):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            match = USER_REQUEST_RE.search(value)
            return match.group(1).strip() if match else value.strip()
    return ""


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
    except OSError:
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


def _extract_event_content(event: dict[str, Any]) -> str:
    """Extract string content from a transcript event dict."""
    if event.get("type") not in {"USER_INPUT", "user"}:
        return ""
    content = event.get("content")
    if isinstance(content, str):
        return content
    message = event.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    return ""


def _parse_transcript_line(line: str) -> str:
    """Return user request text from a single transcript line if present."""
    text = line.strip()
    if not text:
        return ""
    try:
        event = json.loads(text)
    except json.JSONDecodeError:
        return ""
    if not isinstance(event, dict):
        return ""
    content = _extract_event_content(event)
    if not content:
        return ""
    match = USER_REQUEST_RE.search(content)
    return match.group(1).strip() if match else content.strip()


def _load_transcript_lines(transcript_path: Any) -> list[str]:
    """Read lines from transcript path, returning empty on error."""
    if not transcript_path:
        return []
    path = Path(str(transcript_path))
    if not path.is_file():
        return []
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _derive_prompt_digest(text: str) -> str:
    """Compute a short deterministic digest for a user request string."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def load_latest_user_request_record(
    payload: dict[str, Any],
) -> tuple[str, str]:
    """Return latest owner request text and a stable per-message turn key."""
    direct = extract_prompt_text(payload)
    transcript_path = payload.get("transcriptPath") or payload.get(
        "transcript_path"
    )
    lines = _load_transcript_lines(transcript_path)
    for idx in range(len(lines) - 1, -1, -1):
        result = _parse_transcript_line(lines[idx])
        if not result:
            continue
        if not direct or result == direct:
            return result, f"t{idx}:{_derive_prompt_digest(result)}"
        break
    if direct:
        return direct, f"direct:{_derive_prompt_digest(direct)}"
    return "", ""


def extract_latest_user_request(payload: dict[str, Any]) -> str:
    """Return the latest user request text from the payload or transcript."""
    prompt, _turn_key = load_latest_user_request_record(payload)
    return prompt


def _extract_direct_exit_code(payload: dict[str, Any]) -> int | None:
    """Extract an integer command exit code directly from payload if set."""
    containers: list[Any] = [payload]
    for container_key in ("toolResponse", "toolOutput", "toolResult"):
        nested = payload.get(container_key)
        if isinstance(nested, dict):
            containers.append(nested)
    for container in containers:
        for key in ("exitCode", "exit_code", "returncode", "statusCode"):
            val = container.get(key)
            if isinstance(val, int) and not isinstance(val, bool):
                return val
    return None


def _inspect_command_output_text(text: str) -> bool | None:
    """Inspect command output text for Antigravity exit status markers."""
    match = COMMAND_EXIT_RE.search(text)
    if match:
        return int(match.group(1)) != 0
    if "Encountered error in step execution" in text:
        return True
    return None


def _inspect_generic_step_outcome(
    event: dict[str, Any],
) -> tuple[bool | None, str]:
    """Classify one transcript GENERIC step into (has_error, output_text)."""
    content = event.get("content")
    text = content if isinstance(content, str) else ""
    parsed = _inspect_command_output_text(text)
    if parsed is not None:
        return parsed, text
    if event.get("status") == "ERROR":
        return True, text
    return None, text


def _load_step_output_file(
    transcript_path: Any, step_index: int
) -> tuple[bool | None, str]:
    """Read sibling .system_generated/steps/<idx>/output.txt if present."""
    if not transcript_path:
        return None, ""
    tpath = Path(str(transcript_path))
    step_file = tpath.parent.parent / "steps" / str(step_index) / "output.txt"
    if not step_file.is_file():
        return None, ""
    try:
        text = step_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, ""
    return _inspect_command_output_text(text), text


def _find_planner_response_event(
    events: list[dict[str, Any]], step_idx: int
) -> dict[str, Any] | None:
    """Return the latest PLANNER_RESPONSE event matching step_idx."""
    for event in reversed(events):
        if (
            event.get("type") == "PLANNER_RESPONSE"
            and event.get("step_index") == step_idx
        ):
            return event
    return None


def _resolve_parallel_tool_indices(
    tool_calls: list[Any], step_idx: int, target_command: str
) -> list[int]:
    """Return step indices of tool calls matching target_command."""
    expected = target_command.strip()
    if not expected:
        return []
    matched: list[int] = []
    for offset, call in enumerate(tool_calls):
        if not isinstance(call, dict):
            continue
        args = call.get("args") or call.get("arguments") or {}
        if isinstance(args, dict) and extract_command(args).strip() == expected:
            matched.append(step_idx + 1 + offset)
    return matched


def _resolve_candidate_step_indices(
    events: list[dict[str, Any]], step_idx: int, target_command: str
) -> list[int]:
    """Resolve GENERIC step indices for a tool step including parallel calls."""
    planner_event = _find_planner_response_event(events, step_idx)
    if planner_event is None:
        return [step_idx, step_idx + 1]

    tool_calls = planner_event.get("tool_calls")
    if not isinstance(tool_calls, list) or not tool_calls:
        return [step_idx, step_idx + 1]

    matched = _resolve_parallel_tool_indices(
        tool_calls, step_idx, target_command
    )
    if matched:
        return matched
    return [step_idx + 1 + pos for pos in range(len(tool_calls))]


def _parse_transcript_events(transcript_path: Any) -> list[dict[str, Any]]:
    """Parse JSON object events from transcript_path, skipping invalid lines."""
    events: list[dict[str, Any]] = []
    for raw in _load_transcript_lines(transcript_path):
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            events.append(obj)
    return events


def _find_candidate_outcome(
    transcript_path: Any,
    events: list[dict[str, Any]],
    candidates: list[int],
) -> tuple[bool | None, str]:
    """Resolve command outcome from step output files or GENERIC log steps."""
    for cand in candidates:
        step_outcome, step_text = _load_step_output_file(transcript_path, cand)
        if step_outcome is not None:
            return step_outcome, step_text

    candidate_set = set(candidates)
    for event in reversed(events):
        if (
            event.get("type") == "GENERIC"
            and event.get("step_index") in candidate_set
        ):
            outcome, text = _inspect_generic_step_outcome(event)
            if outcome is not None:
                return outcome, text
    return None, ""


def load_command_execution_outcome(
    payload: dict[str, Any],
) -> tuple[bool | None, str]:
    """Return (has_error, output_text) from payload, steps dir, or logs."""
    error = payload.get("error")
    if error:
        return True, str(error)
    exit_code = _extract_direct_exit_code(payload)
    if exit_code is not None:
        return exit_code != 0, ""

    step_idx = payload.get("stepIdx")
    if not isinstance(step_idx, int) or isinstance(step_idx, bool):
        return None, ""

    transcript_path = payload.get("transcriptPath") or payload.get(
        "transcript_path"
    )
    target_command = extract_command(extract_tool_input(payload))
    events = _parse_transcript_events(transcript_path)
    candidates = _resolve_candidate_step_indices(
        events, step_idx, target_command
    )
    return _find_candidate_outcome(transcript_path, events, candidates)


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
