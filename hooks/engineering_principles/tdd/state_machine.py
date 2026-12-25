"""TDD stage transitions and PreToolUse/PostToolUse/Stop verdicts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from engineering_principles.runtime.config import MUTATING_TOOLS
from engineering_principles.runtime.payload import extract_tool_input
from engineering_principles.runtime.payload import (
    load_latest_user_request_record,
)
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.runtime.state import resolve_workspace_root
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
from engineering_principles.tdd.auth import record_tdd_prompt_authorization
from engineering_principles.tdd.commands import reconcile_tdd_pending_commands
from engineering_principles.tdd.commands import record_tdd_shell_post_tool
from engineering_principles.tdd.paths import is_git_dirty_path
from engineering_principles.tdd.paths import is_tdd_production_path
from engineering_principles.tdd.paths import is_tdd_test_path
from engineering_principles.tdd.tokens import is_non_behavioral_edit
from engineering_principles.tdd.tokens import is_non_behavioral_tool_edit
from engineering_principles.tdd.tokens import is_scaffolding_only_text


def find_tdd_write_deny_reason(
    payload: dict[str, Any],
    path: str,
    text: str,
    *,
    before: str = "",
) -> str | None:
    """Return deny reason if writing production code violates TDD stages."""
    if not path:
        return None
    workspace_root = resolve_workspace_root(payload)
    if not is_tdd_production_path(path, workspace_root):
        return None

    reconcile_tdd_pending_commands(payload)
    state = load_state(payload)
    stage = state.get(KEY_STAGE, STAGE_IDLE)
    if stage in {STAGE_IDLE, STAGE_GREEN_AUTHORIZED, STAGE_GREEN_VERIFIED}:
        return None

    prompt, turn_key = load_latest_user_request_record(payload)
    if prompt and record_tdd_prompt_authorization(
        payload, prompt, turn_key=turn_key
    ):
        return None

    tool_input_data = extract_tool_input(payload)
    if is_non_behavioral_tool_edit(
        path, tool_input_data, before_fallback=before
    ):
        return None
    if before and is_non_behavioral_edit(path, before, text):
        return None

    if stage == STAGE_RED_PENDING and not is_scaffolding_only_text(
        text, path=path
    ):
        return (
            "202_Test_Driven_Development.md § 202(a)(1). Red step "
            "scaffolding: writing business logic or control flow before "
            "owner green authorization is prohibited. Only stubs and "
            "type signatures are permitted."
        )
    if stage == STAGE_RED_VERIFIED:
        return (
            "202_Test_Driven_Development.md § 202(c). Gate transition: owner "
            "authorization is required before advancing into green step and "
            "modifying production code."
        )
    return None


def record_tdd_test_mutation(
    state: dict[str, Any], path: str, stage: str
) -> bool:
    """Record test file mutation and transition state to red_pending."""
    if stage != STAGE_GREEN_AUTHORIZED:
        state[KEY_STAGE] = STAGE_RED_PENDING
    mods = state.setdefault(KEY_MODIFIED_TESTS, [])
    if path and path not in mods:
        mods.append(path)
    state[KEY_LINT_VERIFIED] = False
    return True


def record_tdd_production_mutation(state: dict[str, Any], stage: str) -> bool:
    """Record production file mutation under green_authorized stage."""
    if stage != STAGE_GREEN_AUTHORIZED:
        return False
    state[KEY_PROD_MUTATED_IN_GREEN] = True
    state[KEY_TESTS_PASSED_IN_GREEN] = False
    state[KEY_LINT_VERIFIED] = False
    return True


def record_tdd_mutation_tool(
    state: dict[str, Any], path: str, workspace_root: Path, stage: str
) -> bool:
    """Record file mutation from a mutating tool call."""
    if is_tdd_test_path(path):
        return record_tdd_test_mutation(state, path, stage)
    if is_tdd_production_path(path, workspace_root):
        return record_tdd_production_mutation(state, stage)
    return False


def record_tdd_post_tool(
    payload: dict[str, Any], tool: str, path: str, command: str
) -> None:
    """Record test modifications, test runner executions, and linter runs."""
    state = load_state(payload)
    stage = state.get(KEY_STAGE, STAGE_IDLE)
    changed = False

    if tool in MUTATING_TOOLS:
        tool_input_data = extract_tool_input(payload)
        if not is_non_behavioral_tool_edit(
            path, tool_input_data, before_fallback=""
        ):
            workspace_root = resolve_workspace_root(payload)
            changed = (
                record_tdd_mutation_tool(state, path, workspace_root, stage)
                or changed
            )

    if command:
        changed = (
            record_tdd_shell_post_tool(state, payload, command, stage)
            or changed
        )

    if changed:
        persist_state(payload, state)


def find_green_authorized_block_reason(
    state: dict[str, Any],
) -> str | None:
    """Return deny reason if green stage mutations lack test or lint proof."""
    mutated = state.get(KEY_PROD_MUTATED_IN_GREEN)
    passed = state.get(KEY_TESTS_PASSED_IN_GREEN)
    linted = state.get(KEY_LINT_VERIFIED)
    if mutated and not passed:
        return (
            "202_Test_Driven_Development.md § 202(e). Post-authorization "
            "verification: automated tests covering green implementation "
            "must be executed and pass."
        )
    if mutated and not linted:
        return (
            "202_Test_Driven_Development.md § 202(e). Post-authorization "
            "verification: applicable linters must pass on green changes."
        )
    return None


def find_tdd_stop_block_reason(payload: dict[str, Any]) -> str | None:
    """Return stop reason when turn concludes without meeting TDD checks."""
    reconcile_tdd_pending_commands(payload)
    state = load_state(payload)
    stage = state.get(KEY_STAGE, STAGE_IDLE)
    workspace_root = resolve_workspace_root(payload)

    if stage in {STAGE_RED_PENDING, STAGE_GREEN_VERIFIED, STAGE_RED_VERIFIED}:
        mods = state.get(KEY_MODIFIED_TESTS, [])
        if mods and not any(is_git_dirty_path(p, workspace_root) for p in mods):
            state[KEY_STAGE] = STAGE_IDLE
            state[KEY_MODIFIED_TESTS] = []
            state[KEY_PENDING_COMMANDS] = []
            persist_state(payload, state)
            return None

    if stage == STAGE_RED_PENDING:
        return (
            "202_Test_Driven_Development.md § 202(b)(1). Modified tests must "
            "be executed to verify test execution results prior to ending turn."
        )
    if stage == STAGE_GREEN_VERIFIED:
        if not state.get(KEY_LINT_VERIFIED):
            return (
                "202_Test_Driven_Development.md § 202(d). Pre-presentation "
                "lint: all applicable linters must pass on modified tests "
                "before concluding."
            )
        state[KEY_STAGE] = STAGE_IDLE
        state[KEY_MODIFIED_TESTS] = []
        persist_state(payload, state)
        return None
    if stage == STAGE_RED_VERIFIED and not state.get(KEY_LINT_VERIFIED):
        return (
            "202_Test_Driven_Development.md § 202(d). Pre-presentation lint: "
            "all applicable linters must pass on modified tests before "
            "presentation."
        )
    if stage == STAGE_GREEN_AUTHORIZED:
        return find_green_authorized_block_reason(state)
    return None
