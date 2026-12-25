"""Hook event dispatch and process entry."""

from __future__ import annotations

import json
import sys
import traceback
from typing import Any

from engineering_principles.gates.drift import find_drift_gate_reason
from engineering_principles.gates.drift import record_mutation
from engineering_principles.gates.drift import record_read
from engineering_principles.gates.iac import find_write_deny_reason
from engineering_principles.gates.iac import record_leave
from engineering_principles.gates.selinux import find_selinux_deny_reason
from engineering_principles.gates.stateless import derive_composed_module_text
from engineering_principles.gates.stateless import emit_post_write_scan
from engineering_principles.gates.stateless import extract_shell_write_payloads
from engineering_principles.gates.stateless import find_module_stateless_reason
from engineering_principles.gates.stateless import find_stop_stateless_reason
from engineering_principles.gates.stateless import record_skill_module_write
from engineering_principles.gates.stateless import resolve_skill_module_paths
from engineering_principles.runtime.config import GREEN_AUTH_RE
from engineering_principles.runtime.config import MAX_STOP_CONTINUATIONS
from engineering_principles.runtime.config import MUTATING_TOOLS
from engineering_principles.runtime.config import READ_TOOLS
from engineering_principles.runtime.config import (
    STOP_BYPASS_TERMINATION_REASONS,
)
from engineering_principles.runtime.payload import extract_chunk_edit_pairs
from engineering_principles.runtime.payload import extract_command
from engineering_principles.runtime.payload import extract_file_path
from engineering_principles.runtime.payload import extract_new_text
from engineering_principles.runtime.payload import extract_prompt_text
from engineering_principles.runtime.payload import extract_tool_input
from engineering_principles.runtime.payload import find_content_edit_pair
from engineering_principles.runtime.payload import find_single_edit_pair
from engineering_principles.runtime.payload import (
    load_latest_user_request_record,
)
from engineering_principles.runtime.payload import load_old_text
from engineering_principles.runtime.payload import normalize_event
from engineering_principles.runtime.payload import normalize_tool
from engineering_principles.runtime.protocol import emit_allow
from engineering_principles.runtime.protocol import emit_deny
from engineering_principles.runtime.protocol import emit_stop_block
from engineering_principles.runtime.protocol import is_antigravity_payload
from engineering_principles.runtime.protocol import resolve_pre_tool_exit_code
from engineering_principles.runtime.state import is_hook_disabled
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.runtime.state import resolve_workspace_root
from engineering_principles.tdd.auth import record_tdd_prompt_authorization
from engineering_principles.tdd.commands import reconcile_tdd_pending_commands
from engineering_principles.tdd.state_machine import find_tdd_stop_block_reason
from engineering_principles.tdd.state_machine import find_tdd_write_deny_reason
from engineering_principles.tdd.state_machine import record_tdd_post_tool


def _derive_chunks_module_text(chunks: list[Any], file_before: str) -> str:
    """Derive composite module text from multi-replace chunks."""
    result = file_before
    accumulated: list[str] = []
    for target, repl in extract_chunk_edit_pairs(chunks):
        if repl:
            accumulated.append(repl)
        if target and target in result:
            result = result.replace(target, repl, 1)
    if result != file_before:
        return result
    return "\n".join(accumulated)


def _extract_module_scan_text(
    tool_input_data: dict[str, Any], file_before: str
) -> str:
    """Derive composite module text from tool input strings."""
    content_pair = find_content_edit_pair(tool_input_data, file_before)
    content_str = content_pair[1] if content_pair is not None else ""
    single = find_single_edit_pair(tool_input_data)
    old_str, new_str = single if single is not None else ("", "")
    base_text = derive_composed_module_text(
        content_str, file_before, old_str, new_str
    )
    if base_text:
        return base_text
    chunks = tool_input_data.get("ReplacementChunks")
    if isinstance(chunks, list):
        return _derive_chunks_module_text(chunks, file_before)
    return ""


def _find_module_stateless_violation(
    tool_input_data: dict[str, Any],
    path: str,
    command_text: str,
    file_before: str,
    cwd: str,
    root: str,
) -> str | None:
    """Return deny reason if modifying a skill module violates statelessness."""
    scan = _extract_module_scan_text(tool_input_data, file_before)
    blobs = [
        item
        for item in (scan, *extract_shell_write_payloads(command_text))
        if item
    ]
    for item in resolve_skill_module_paths(path, command_text, cwd, root):
        for blob in blobs:
            reason = find_module_stateless_reason(item, blob)
            if reason:
                return reason
    return None


def _extract_nested_texts(value: Any) -> list[str]:
    """Collect string leaves recursively from dicts and lists."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        items: list[str] = []
        for child in value.values():
            items.extend(_extract_nested_texts(child))
        return items
    if isinstance(value, list):
        items = []
        for child in value:
            items.extend(_extract_nested_texts(child))
        return items
    return []


def find_ask_question_deny_reason(payload: dict[str, Any]) -> str | None:
    """Block ask_question attempts to solicit or substitute green auth."""
    if normalize_tool(payload) != "askquestion":
        return None
    state = load_state(payload)
    stage = str(state.get("tdd_stage") or "idle")
    if stage not in {
        "red_pending_verification",
        "red_verified",
    }:
        return None
    combined = "\n".join(_extract_nested_texts(extract_tool_input(payload)))
    if not combined:
        return None
    if "授權轉綠" in combined or GREEN_AUTH_RE.search(combined):
        return (
            "TDD gate (§ 202): ask_question MUST NOT solicit or substitute "
            "for green authorization. Present failing red test output in "
            "response prose and wait for explicit chat authorization."
        )
    return None


def intercept_pre_tool_use(payload: dict[str, Any]) -> int:
    """Evaluate a PreToolUse payload and deny forbidden writes."""
    tool = normalize_tool(payload)
    tool_input_data = extract_tool_input(payload)
    path = extract_file_path(tool_input_data)
    if tool in READ_TOOLS and path:
        record_read(payload, path)
        return emit_allow()

    ask_deny = find_ask_question_deny_reason(payload)
    if ask_deny:
        return emit_deny(
            ask_deny, exit_code=resolve_pre_tool_exit_code(payload)
        )

    if tool not in MUTATING_TOOLS:
        return emit_allow()

    exit_code = resolve_pre_tool_exit_code(payload)
    drift_reason = find_drift_gate_reason(payload, path)
    if drift_reason:
        return emit_deny(drift_reason, exit_code=exit_code)

    root = str(resolve_workspace_root(payload))
    cwd = str(payload.get("cwd") or root)
    command_text = extract_command(tool_input_data)
    file_before = load_old_text({}, path)
    module_reason = _find_module_stateless_violation(
        tool_input_data, path, command_text, file_before, cwd, root
    )
    if module_reason:
        return emit_deny(module_reason, exit_code=exit_code)

    text = extract_new_text(tool_input_data)
    selinux_reason = find_selinux_deny_reason(path, text, command_text)
    if selinux_reason:
        return emit_deny(selinux_reason, exit_code=exit_code)

    before = load_old_text(tool_input_data, path)
    tdd_reason = find_tdd_write_deny_reason(payload, path, text, before=before)
    if tdd_reason:
        return emit_deny(tdd_reason, exit_code=exit_code)

    reason = find_write_deny_reason(
        payload, path, text, command_text, before=before
    )
    if reason:
        return emit_deny(reason, exit_code=exit_code)
    return emit_allow()


def intercept_post_tool_use(payload: dict[str, Any]) -> int:
    """Record reads and scan a skill-module file after a successful write."""
    tool = normalize_tool(payload)
    tool_input_data = extract_tool_input(payload)
    path = extract_file_path(tool_input_data)
    command_text = extract_command(tool_input_data)
    root = str(resolve_workspace_root(payload))
    cwd = str(payload.get("cwd") or root)
    if tool in READ_TOOLS and path:
        record_read(payload, path)
    if tool in MUTATING_TOOLS:
        if path:
            record_mutation(payload, path)
        for item in resolve_skill_module_paths(path, command_text, cwd, root):
            record_skill_module_write(payload, item)
            emit_post_write_scan(item, root)
    record_tdd_post_tool(payload, tool, path, command_text)
    return 0


def _clear_stop_loop_state(payload: dict[str, Any]) -> None:
    """Clear Stop continuation loop counters when a turn finishes or clears."""
    state = load_state(payload)
    if state.get("stop_block_count") or state.get("last_stop_block_reason"):
        state["stop_block_count"] = 0
        state["last_stop_block_reason"] = ""
        persist_state(payload, state)


def intercept_stop(payload: dict[str, Any]) -> int:
    """Block turn when statelessness or TDD requirements are not met."""
    termination_reason = str(payload.get("terminationReason") or "").strip()
    if termination_reason in STOP_BYPASS_TERMINATION_REASONS or (
        bool(termination_reason) and termination_reason != "NO_TOOL_CALL"
    ):
        _clear_stop_loop_state(payload)
        return 0

    is_agy = is_antigravity_payload(payload)
    reason = find_stop_stateless_reason(payload) or find_tdd_stop_block_reason(
        payload
    )
    if not reason:
        _clear_stop_loop_state(payload)
        return 0

    state = load_state(payload)
    _prompt, turn_key = load_latest_user_request_record(payload)
    if turn_key and turn_key != state.get("last_stop_turn_key"):
        state["stop_block_count"] = 0
        state["last_stop_block_reason"] = ""
        state["last_stop_turn_key"] = turn_key
    continuation_active = bool(
        payload.get("continuationActive") or payload.get("stop_hook_active")
    )
    block_count = int(state.get("stop_block_count") or 0)
    same_reason_repeat = continuation_active and (
        reason == state.get("last_stop_block_reason")
    )
    if same_reason_repeat or block_count >= MAX_STOP_CONTINUATIONS:
        return 0

    state["stop_block_count"] = block_count + 1
    state["last_stop_block_reason"] = reason
    if turn_key:
        state["last_stop_turn_key"] = turn_key
    persist_state(payload, state)
    return emit_stop_block(reason, is_agy=is_agy)


def intercept_user_prompt(payload: dict[str, Any]) -> int:
    """Record leave phrases, auth, and reset Stop counters on new turns."""
    event = normalize_event(payload)
    transcript_prompt, turn_key = load_latest_user_request_record(payload)
    prompt = extract_prompt_text(payload) or transcript_prompt
    state = load_state(payload)
    turn_changed = bool(
        turn_key and turn_key != state.get("last_stop_turn_key")
    )
    prompt_changed = bool(prompt and prompt != state.get("last_prompt"))
    is_new_turn = event == "userpromptsubmit" or turn_changed or prompt_changed
    if is_new_turn and (
        state.get("stop_block_count")
        or state.get("last_stop_block_reason")
        or turn_changed
        or prompt_changed
    ):
        state["stop_block_count"] = 0
        state["last_stop_block_reason"] = ""
        if turn_key:
            state["last_stop_turn_key"] = turn_key
        if prompt:
            state["last_prompt"] = prompt
        persist_state(payload, state)
    if prompt:
        record_leave(payload, prompt)
        record_tdd_prompt_authorization(payload, prompt, turn_key=turn_key)
    return 0


def intercept_post_invocation(payload: dict[str, Any]) -> int:
    """Reconcile pending TDD command results after tool batch finishes."""
    reconcile_tdd_pending_commands(payload)
    return 0


def intercept_session_start(payload: dict[str, Any]) -> int:
    """Create session state. Inject no context."""
    load_state(payload)
    return 0


def dispatch(payload: dict[str, Any]) -> int:
    """Route one hook payload to the matching handler."""
    if is_hook_disabled():
        return emit_allow() if normalize_event(payload) == "pretooluse" else 0
    event = normalize_event(payload)
    if event == "pretooluse":
        return intercept_pre_tool_use(payload)
    if event == "posttooluse":
        return intercept_post_tool_use(payload)
    if event == "postinvocation":
        return intercept_post_invocation(payload)
    if event in {"userpromptsubmit", "preinvocation"}:
        return intercept_user_prompt(payload)
    if event == "sessionstart":
        return intercept_session_start(payload)
    if event in {"stop", "subagentstop"}:
        return intercept_stop(payload)
    return 0


def main() -> int:
    """Read stdin JSON and dispatch. Tests live in pytest."""
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"invalid hook payload: {exc}\n")
        return 0
    if not isinstance(payload, dict):
        return 0
    try:
        return dispatch(payload)
    except Exception as exc:  # noqa: BLE001
        event = normalize_event(payload)
        sys.stderr.write(f"engineering-principles hook error: {exc}\n")
        traceback.print_exc(file=sys.stderr)
        if event == "pretooluse" and normalize_tool(payload) in MUTATING_TOOLS:
            return emit_deny(
                f"hook error while evaluating a write: {exc}",
                exit_code=resolve_pre_tool_exit_code(payload),
            )
        return 0
