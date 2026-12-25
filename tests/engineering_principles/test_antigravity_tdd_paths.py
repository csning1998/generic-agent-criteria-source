"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

from pathlib import Path

import pytest
from agy_support import _agy_payload
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.auth import record_tdd_prompt_authorization
from engineering_principles.tdd.state_machine import find_tdd_stop_block_reason
from engineering_principles.tdd.state_machine import find_tdd_write_deny_reason
from engineering_principles.tdd.state_machine import record_tdd_post_tool
from engineering_principles.tdd.tokens import is_scaffolding_only_text


def test_find_tdd_write_deny_reason_red_pending_allows_scaffolding_stub(
    agy_workspace: Path,
) -> None:
    """Allow scaffolding stub writes in red_pending_verification stage."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_pending_verification"
    persist_state(payload, state)

    prod_file = agy_workspace / "service.py"
    prod_file.write_text("# existing\n", encoding="utf-8")
    stub_code = "def calc():\n    pass\n"
    reason = find_tdd_write_deny_reason(payload, str(prod_file), stub_code)
    assert reason is None


def test_find_tdd_write_deny_reason_green_authorized_allows_logic_write(
    agy_workspace: Path,
) -> None:
    """Allow business logic writes when stage is green_authorized."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "green_authorized"
    persist_state(payload, state)

    prod_file = agy_workspace / "service.py"
    prod_file.write_text("# existing\n", encoding="utf-8")
    logic_code = "def calc():\n    return 42\n"
    reason = find_tdd_write_deny_reason(payload, str(prod_file), logic_code)
    assert reason is None


def test_find_tdd_stop_block_reason_red_pending_verification_blocks_stop(
    agy_workspace: Path,
) -> None:
    """Block Stop when modified tests have not been executed."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_pending_verification"
    state["tdd_modified_tests"] = ["tests/test_foo.py"]
    persist_state(payload, state)

    reason = find_tdd_stop_block_reason(payload)
    assert reason is not None
    assert "202(b)(1)" in reason


def test_find_tdd_stop_block_reason_green_verified_requires_lint_then_idle(
    agy_workspace: Path,
) -> None:
    """Require linter verification in green_verified, then clear to idle."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "green_verified"
    state["tdd_lint_verified"] = False
    persist_state(payload, state)

    reason = find_tdd_stop_block_reason(payload)
    assert reason is not None
    assert "202(d)" in reason

    state["tdd_lint_verified"] = True
    persist_state(payload, state)
    assert find_tdd_stop_block_reason(payload) is None
    updated = load_state(payload)
    assert updated["tdd_stage"] == "idle"
    assert updated["tdd_modified_tests"] == []


def test_find_tdd_stop_block_reason_red_verified_without_lint_blocks_stop(
    agy_workspace: Path,
) -> None:
    """Block Stop when failing tests are verified but linter has not passed."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    state["tdd_lint_verified"] = False
    persist_state(payload, state)

    reason = find_tdd_stop_block_reason(payload)
    assert reason is not None
    assert "202(d)" in reason


def test_find_tdd_stop_block_reason_red_verified_with_lint_returns_none(
    agy_workspace: Path,
) -> None:
    """Allow Stop when tests failed with assertion and linter passed."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    state["tdd_lint_verified"] = True
    persist_state(payload, state)

    reason = find_tdd_stop_block_reason(payload)
    assert reason is None


def test_find_tdd_stop_block_reason_green_authorized_without_tests_blocks_stop(
    agy_workspace: Path,
) -> None:
    """Block Stop in green stage when production mutated but tests unpassed."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "green_authorized"
    state["tdd_prod_mutated_in_green"] = True
    state["tdd_tests_passed_in_green"] = False
    persist_state(payload, state)

    reason = find_tdd_stop_block_reason(payload)
    assert reason is not None
    assert "202(e)" in reason


def test_find_tdd_stop_block_reason_green_with_tests_and_lint_returns_none(
    agy_workspace: Path,
) -> None:
    """Allow Stop in green stage when both tests and linter passed."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "green_authorized"
    state["tdd_prod_mutated_in_green"] = True
    state["tdd_tests_passed_in_green"] = True
    state["tdd_lint_verified"] = True
    persist_state(payload, state)

    reason = find_tdd_stop_block_reason(payload)
    assert reason is None


def test_record_tdd_post_tool_test_mutation_transitions_stage_to_red_pending(
    agy_workspace: Path,
) -> None:
    """Transition stage to red_pending when test file is mutated."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    record_tdd_post_tool(
        payload, "editfile", str(agy_workspace / "tests/test_x.py"), ""
    )
    state = load_state(payload)
    assert state.get("tdd_stage") == "red_pending_verification"
    assert "tests/test_x.py" in str(state.get("tdd_modified_tests", []))


@pytest.mark.parametrize(
    "phrase",
    [
        "測試已經通過紅燈，可以轉綠",
        "proceed to green",
        "authorize green now",
    ],
)
def test_record_tdd_prompt_authorization_green_phrase_advances_stage_to_green(
    agy_workspace: Path,
    phrase: str,
) -> None:
    """Advance tdd_stage to green_authorized on prompt authorization phrase."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    persist_state(payload, state)

    record_tdd_prompt_authorization(payload, phrase)
    updated = load_state(payload)
    assert updated.get("tdd_stage") == "green_authorized"


def test_is_scaffolding_only_text_docstring_with_keywords_returns_true() -> (
    None
):
    """Docstrings containing control keywords remain valid scaffolding stubs."""
    stub = (
        "def calculate_tax(amount: int) -> int:\n"
        '    """Compute tax for the given case and return amount."""\n'
        "    pass\n"
    )
    assert is_scaffolding_only_text(stub) is True


def test_find_tdd_write_deny_reason_green_verified_allows_logic_write(
    agy_workspace: Path,
) -> None:
    """Allow passing-code refactoring writes when stage is green_verified."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "green_verified"
    persist_state(payload, state)

    prod_file = agy_workspace / "service.py"
    prod_file.write_text("# existing\n", encoding="utf-8")
    logic_code = "def calc():\n    return 42\n"
    reason = find_tdd_write_deny_reason(payload, str(prod_file), logic_code)
    assert reason is None


def test_record_tdd_green_stage_order_independent_completion(
    agy_workspace: Path,
) -> None:
    """Linter before test runner also resets green stage to idle."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "green_authorized"
    state["tdd_prod_mutated_in_green"] = True
    persist_state(payload, state)

    # Linter runs first
    record_tdd_post_tool(payload, "runcommand", "", "ruff check .")
    mid_state = load_state(payload)
    assert mid_state["tdd_stage"] == "green_authorized"
    assert mid_state["tdd_lint_verified"] is True

    # Test runner runs second
    record_tdd_post_tool(payload, "runcommand", "", "pytest")
    final_state = load_state(payload)
    assert final_state["tdd_stage"] == "idle"
    assert final_state["tdd_modified_tests"] == []


def test_record_tdd_green_stage_requires_prod_mutation_before_idle(
    agy_workspace: Path,
) -> None:
    """Tests and linter before prod mutation do not reset stage to idle."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "green_authorized"
    state["tdd_prod_mutated_in_green"] = False
    persist_state(payload, state)

    record_tdd_post_tool(payload, "runcommand", "", "pytest")
    record_tdd_post_tool(payload, "runcommand", "", "ruff check .")
    updated = load_state(payload)
    assert updated["tdd_stage"] == "green_authorized"


def test_record_tdd_test_and_linter_failure_resets_pass_flags() -> None:
    """Subsequent test or linter failure resets green verified flags."""
    from engineering_principles.tdd.commands import record_tdd_linter
    from engineering_principles.tdd.commands import record_tdd_test_runner

    state = {
        "tdd_stage": "green_authorized",
        "tdd_tests_passed_in_green": True,
        "tdd_lint_verified": True,
    }
    record_tdd_test_runner(state, "green_authorized", has_error=True)
    assert state["tdd_tests_passed_in_green"] is False

    record_tdd_linter(state, "green_authorized", has_error=True)
    assert state["tdd_lint_verified"] is False
