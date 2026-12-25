"""TDD test/linter command recognition, attribution, and reconciliation."""

from __future__ import annotations

import re
from typing import Any

from engineering_principles.runtime.config import COMPOSITE_VERIFY_CMD_RE
from engineering_principles.runtime.config import LINTER_CMD_RE
from engineering_principles.runtime.config import TEST_RUNNER_CMD_RE
from engineering_principles.runtime.payload import extract_command
from engineering_principles.runtime.payload import extract_tool_input
from engineering_principles.runtime.payload import (
    load_command_execution_outcome,
)
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd import KEY_LINT_VERIFIED
from engineering_principles.tdd import KEY_MODIFIED_TESTS
from engineering_principles.tdd import KEY_PENDING_COMMANDS
from engineering_principles.tdd import KEY_PROD_MUTATED_IN_GREEN
from engineering_principles.tdd import KEY_STAGE
from engineering_principles.tdd import KEY_TESTS_PASSED_IN_GREEN
from engineering_principles.tdd import STAGE_GREEN_AUTHORIZED
from engineering_principles.tdd import STAGE_GREEN_VERIFIED
from engineering_principles.tdd import STAGE_IDLE
from engineering_principles.tdd import STAGE_RED_PENDING
from engineering_principles.tdd import STAGE_RED_VERIFIED


def _reconcile_green_completion(state: dict[str, Any]) -> None:
    """Transition green_authorized stage to idle when all checks pass."""
    if (
        state.get(KEY_PROD_MUTATED_IN_GREEN)
        and state.get(KEY_TESTS_PASSED_IN_GREEN)
        and state.get(KEY_LINT_VERIFIED)
    ):
        state[KEY_STAGE] = STAGE_IDLE
        state[KEY_MODIFIED_TESTS] = []


def record_tdd_test_runner(
    state: dict[str, Any], stage: str, has_error: bool
) -> bool:
    """Record test runner result and update stage accordingly."""
    if stage in {STAGE_RED_PENDING, STAGE_RED_VERIFIED, STAGE_GREEN_VERIFIED}:
        if has_error:
            state[KEY_STAGE] = STAGE_RED_VERIFIED
        elif state.get(KEY_LINT_VERIFIED):
            state[KEY_STAGE] = STAGE_IDLE
            state[KEY_MODIFIED_TESTS] = []
        else:
            state[KEY_STAGE] = STAGE_GREEN_VERIFIED
        return True
    if stage == STAGE_GREEN_AUTHORIZED:
        state[KEY_TESTS_PASSED_IN_GREEN] = not has_error
        if not has_error:
            _reconcile_green_completion(state)
        return True
    return False


def record_tdd_linter(
    state: dict[str, Any], stage: str, has_error: bool
) -> bool:
    """Record linter execution and advance idle stage when complete."""
    state[KEY_LINT_VERIFIED] = not has_error
    current_stage = str(state.get(KEY_STAGE) or stage)
    if not has_error:
        if current_stage == STAGE_GREEN_AUTHORIZED:
            _reconcile_green_completion(state)
        elif current_stage == STAGE_GREEN_VERIFIED:
            state[KEY_STAGE] = STAGE_IDLE
            state[KEY_MODIFIED_TESTS] = []
    return True


def parse_shell_command_segments(command: str) -> list[str]:
    """Split a compound shell command into individual trimmed segments."""
    if not command:
        return []
    parts = re.split(r"&&|\|\||;", command)
    return [part.strip() for part in parts if part.strip()]


def _inspect_failure_component(output_text: str) -> str:
    """Classify compound command failure into lint, test, or both."""
    if not output_text:
        return "both"
    has_test_fail = bool(
        re.search(
            r"\b\d+\s+failed\b|===+\s*FAILURES\s*===+|"
            r"AssertionError|ERROR\s+collecting|"
            r"---\s+FAIL:|^FAIL\t|"
            r"Test Files\s+\d+\s+failed|^\s*FAIL\s+\S+",
            output_text,
            re.MULTILINE,
        )
    )
    has_lint_fail = bool(
        re.search(
            r"Found \d+ error|\b[EWFD]\d{3,4}\s|"
            r"\b\d+\s+files?\s+would be reformatted|would reformat|"
            r"^#\s+\S+|\bvet:|error TS\d+|"
            r"\d+\s+errors?,\s+\d+\s+warnings?",
            output_text,
            re.MULTILINE,
        )
    )
    if has_lint_fail and not has_test_fail:
        return "lint_failed"
    if has_test_fail and not has_lint_fail:
        return "test_failed"
    return "both"


def _has_lint_before_test_in_and_chain(command: str) -> bool:
    """Return True when a pure && chain runs lint-only before tests."""
    if not command or re.search(r"\|\||;", command):
        return False
    segments = [seg.strip() for seg in command.split("&&") if seg.strip()]
    saw_lint = False
    for seg in segments:
        if COMPOSITE_VERIFY_CMD_RE.search(seg):
            return False
        is_lint = bool(LINTER_CMD_RE.search(seg))
        is_test = bool(TEST_RUNNER_CMD_RE.search(seg))
        if is_test:
            return saw_lint and not is_lint
        if is_lint:
            saw_lint = True
    return False


def _derive_tdd_command_flags(command: str) -> tuple[bool, bool]:
    """Return (has_test, has_lint) flags for segments of command."""
    segments = parse_shell_command_segments(command)
    has_composite = any(COMPOSITE_VERIFY_CMD_RE.search(s) for s in segments)
    has_test = has_composite or any(
        TEST_RUNNER_CMD_RE.search(s) for s in segments
    )
    has_lint = has_composite or any(LINTER_CMD_RE.search(s) for s in segments)
    return has_test, has_lint


def _record_compound_tdd_failure(
    state: dict[str, Any],
    stage: str,
    output_text: str,
    command: str = "",
) -> bool:
    """Record failure attribution for a compound test and linter command."""
    kind = _inspect_failure_component(output_text)
    if kind == "lint_failed":
        return record_tdd_linter(state, stage, True)
    if kind == "test_failed":
        changed = record_tdd_test_runner(state, stage, True)
        if "All checks passed!" in output_text or (
            _has_lint_before_test_in_and_chain(command)
        ):
            changed = record_tdd_linter(state, stage, False) or changed
        return changed
    changed = record_tdd_test_runner(state, stage, True)
    return record_tdd_linter(state, stage, True) or changed


def record_tdd_command(
    state: dict[str, Any],
    command: str,
    has_error: bool,
    stage: str,
    *,
    output_text: str = "",
) -> bool:
    """Record test runner and linter commands from shell tool executions."""
    has_test, has_lint = _derive_tdd_command_flags(command)
    if not has_test and not has_lint:
        return False
    if has_error and has_test and has_lint:
        return _record_compound_tdd_failure(
            state, stage, output_text, command=command
        )

    changed = False
    if has_test:
        changed = record_tdd_test_runner(state, stage, has_error) or changed
    if has_lint:
        changed = record_tdd_linter(state, stage, has_error) or changed
    return changed


def _record_pending_command(
    state: dict[str, Any], payload: dict[str, Any], command: str, stage: str
) -> bool:
    """Store un-flushed TDD command metadata for post-tool reconciliation."""
    has_test, has_lint = _derive_tdd_command_flags(command)
    if not has_test and not has_lint:
        return False
    pending = list(state.get(KEY_PENDING_COMMANDS) or [])
    pending.append(
        {
            "command": command,
            "step_idx": payload.get("stepIdx"),
            "pre_stage": stage,
            "pre_tests_passed_in_green": bool(
                state.get(KEY_TESTS_PASSED_IN_GREEN)
            ),
            "pre_lint_verified": bool(state.get(KEY_LINT_VERIFIED)),
        }
    )
    state[KEY_PENDING_COMMANDS] = pending[-10:]
    return True


def _reconcile_pending_pre_stage(
    state: dict[str, Any],
    item: dict[str, Any],
    has_test: bool,
    has_lint: bool,
) -> str:
    """Restore affected optimistic flags from item and return eval stage."""
    pre_stage = str(item.get("pre_stage") or state.get(KEY_STAGE) or STAGE_IDLE)
    is_red = pre_stage in {
        STAGE_RED_PENDING,
        STAGE_RED_VERIFIED,
        STAGE_GREEN_VERIFIED,
    }
    is_green = pre_stage == STAGE_GREEN_AUTHORIZED and bool(
        state.get(KEY_PROD_MUTATED_IN_GREEN)
    )
    if not is_red and not is_green:
        return str(state.get(KEY_STAGE) or STAGE_IDLE)

    if has_lint:
        state[KEY_LINT_VERIFIED] = bool(item.get("pre_lint_verified"))
    if is_red:
        if has_test:
            state[KEY_STAGE] = pre_stage
        return str(state.get(KEY_STAGE) or pre_stage)

    state[KEY_STAGE] = STAGE_GREEN_AUTHORIZED
    if has_test:
        state[KEY_TESTS_PASSED_IN_GREEN] = bool(
            item.get("pre_tests_passed_in_green")
        )
    return STAGE_GREEN_AUTHORIZED


def _record_pending_command_failure(
    state: dict[str, Any], item: dict[str, Any], cmd: str, output_text: str
) -> None:
    """Apply a reconciled failing TDD command against recorded pre-stage."""
    has_test, has_lint = _derive_tdd_command_flags(cmd)
    eval_stage = _reconcile_pending_pre_stage(state, item, has_test, has_lint)
    record_tdd_command(state, cmd, True, eval_stage, output_text=output_text)


def _reconcile_pending_item(
    state: dict[str, Any], item: Any, transcript_path: Any
) -> tuple[bool, bool]:
    """Reconcile one pending entry, returning (resolved, changed)."""
    if not isinstance(item, dict):
        return True, True
    cmd = str(item.get("command") or "")
    step_idx = item.get("step_idx")
    if not cmd or isinstance(step_idx, bool) or not isinstance(step_idx, int):
        return True, True
    probe = {
        "transcriptPath": transcript_path,
        "stepIdx": step_idx,
        "toolInput": {"CommandLine": cmd},
    }
    outcome, output_text = load_command_execution_outcome(probe)
    if outcome is None:
        return False, False
    if outcome:
        _record_pending_command_failure(state, item, cmd, output_text)
    return True, True


def reconcile_tdd_pending_commands(payload: dict[str, Any]) -> None:
    """Re-evaluate pending TDD commands once transcript/step outputs flush."""
    state = load_state(payload)
    pending = state.get(KEY_PENDING_COMMANDS)
    if not isinstance(pending, list) or not pending:
        return

    transcript_path = payload.get("transcriptPath") or payload.get(
        "transcript_path"
    )
    remaining: list[dict[str, Any]] = []
    changed = False
    for item in pending:
        resolved, item_changed = _reconcile_pending_item(
            state, item, transcript_path
        )
        changed = item_changed or changed
        if not resolved and isinstance(item, dict):
            remaining.append(item)

    if changed:
        state[KEY_PENDING_COMMANDS] = remaining[-10:]
        persist_state(payload, state)


def record_tdd_shell_post_tool(
    state: dict[str, Any], payload: dict[str, Any], command: str, stage: str
) -> bool:
    """Inspect shell tool outcome after execution and record TDD state."""
    payload_cmd = extract_command(extract_tool_input(payload))
    if payload_cmd and payload_cmd != command:
        return record_tdd_command(
            state,
            command,
            bool(payload.get("error")),
            stage,
            output_text="",
        )
    outcome, output_text = load_command_execution_outcome(payload)
    has_error = outcome if outcome is not None else bool(payload.get("error"))
    has_transcript = bool(
        payload.get("transcriptPath") or payload.get("transcript_path")
    )
    changed = False
    if outcome is None and not has_error and has_transcript:
        changed = _record_pending_command(state, payload, command, stage)
    return (
        record_tdd_command(
            state, command, has_error, stage, output_text=output_text
        )
        or changed
    )
