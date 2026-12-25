"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from agy_support import _agy_payload
from agy_support import _run_pre_tool_use
from agy_support import _write_transcript
from engineering_principles.dispatch import intercept_post_tool_use
from engineering_principles.dispatch import intercept_stop
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.paths import is_tdd_production_path
from engineering_principles.tdd.paths import is_tdd_test_path
from engineering_principles.tdd.state_machine import find_tdd_write_deny_reason
from engineering_principles.tdd.tokens import is_scaffolding_only_text


@pytest.mark.parametrize(
    (
        "scenario",
        "file_exists",
        "append_mode",
        "requests",
        "expected_decision",
        "expected_reason_clause",
    ),
    [
        (
            "existing_without_phrase_denies",
            True,
            False,
            ["Please update the file"],
            "deny",
            "201(d)",
        ),
        (
            "existing_with_phrase_allows",
            True,
            False,
            ["allow full overwrite on target.txt"],
            "allow",
            None,
        ),
        (
            "brand_new_path_allows",
            False,
            False,
            [],
            "allow",
            None,
        ),
    ],
)
def test_evaluate_write_file_overwrite_gate_enforces_verdict(
    agy_workspace: Path,
    tmp_path: Path,
    scenario: str,
    file_exists: bool,
    append_mode: bool,
    requests: list[str],
    expected_decision: str,
    expected_reason_clause: str | None,
) -> None:
    """Verify write_file overwrite gate policies (§ 201(d)/(e))."""
    file = agy_workspace / "target.txt"
    if file_exists:
        file.write_text("initial content\n", encoding="utf-8")
    transcript = tmp_path / "transcript.jsonl"
    if requests:
        _write_transcript(transcript, requests)
    payload = _agy_payload(
        "write_file",
        {
            "Path": str(file),
            "Overwrite": True,
            "Append": append_mode,
            "Content": "new content\n",
        },
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    _code, res = _run_pre_tool_use(payload)
    assert res.get("decision") == expected_decision
    if expected_reason_clause:
        assert expected_reason_clause in res.get("reason", "")


@pytest.mark.parametrize(
    (
        "scenario",
        "read_mode",
        "external_drift",
        "expected_decision",
        "expected_reason_clause",
    ),
    [
        (
            "uninspected_denies",
            None,
            False,
            "deny",
            "201(c)",
        ),
        (
            "partial_read_with_byte_offset_denies",
            "partial",
            False,
            "deny",
            "201(c)",
        ),
        (
            "full_read_clean_allows",
            "full",
            False,
            "allow",
            None,
        ),
        (
            "full_read_with_external_drift_denies",
            "full",
            True,
            "deny",
            "201(c)",
        ),
    ],
)
def test_evaluate_edit_file_read_gate_enforces_verdict(
    agy_workspace: Path,
    scenario: str,
    read_mode: str | None,
    external_drift: bool,
    expected_decision: str,
    expected_reason_clause: str | None,
) -> None:
    """Verify edit_file read-before-write invariants (§ 201(c))."""
    file = agy_workspace / "file.txt"
    file.write_text("line 1\nline 2\nline 3\n", encoding="utf-8")
    if read_mode == "partial":
        read_payload = _agy_payload(
            "read_file",
            {"Path": str(file), "ByteOffset": 10},
            workspace_paths=[str(agy_workspace)],
        )
        intercept_post_tool_use(read_payload)
    elif read_mode == "full":
        read_payload = _agy_payload(
            "read_file",
            {"Path": str(file)},
            workspace_paths=[str(agy_workspace)],
        )
        intercept_post_tool_use(read_payload)

    if external_drift:
        file.write_text("line 1 edited externally\n", encoding="utf-8")

    edit_payload = _agy_payload(
        "edit_file",
        {
            "Path": str(file),
            "Target": "line 1",
            "Replacement": "new 1",
        },
        workspace_paths=[str(agy_workspace)],
    )
    _code, res = _run_pre_tool_use(edit_payload)
    assert res.get("decision") == expected_decision
    if expected_reason_clause:
        assert expected_reason_clause in res.get("reason", "")


def test_evaluate_skill_module_stateless_edit_file_flags_violation(
    agy_workspace: Path,
) -> None:
    """Deny stateful content when edit_file writes to a skill module."""
    skill_dir = agy_workspace / "skills" / "skill-module-test" / "scripts"
    skill_dir.mkdir(parents=True, exist_ok=True)
    target = skill_dir / "tool.py"
    target.write_text("pass\n", encoding="utf-8")

    read_payload = _agy_payload(
        "read_file",
        {"Path": str(target)},
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(read_payload)

    edit_payload = _agy_payload(
        "edit_file",
        {
            "Path": str(target),
            "Target": "pass",
            "Replacement": "HOME = '/home/alice/data'\n",
        },
        workspace_paths=[str(agy_workspace)],
    )
    code, res = _run_pre_tool_use(edit_payload)
    assert code == 0
    assert res.get("decision") == "deny"
    assert "a module MUST be stateless" in res.get("reason", "")


def test_dispatch_intercept_stop_under_antigravity_returns_continue_decision(
    agy_workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Stop hook blocks under AGY with decision continue and exit code 0."""
    skill_dir = agy_workspace / "skills" / "skill-module-test" / "scripts"
    skill_dir.mkdir(parents=True, exist_ok=True)
    target = skill_dir / "tool.py"
    target.write_text("HOME = '/home/alice/data'\n", encoding="utf-8")

    post_payload = _agy_payload(
        "write_file",
        {"Path": str(target), "Content": "HOME = '/home/alice/data'\n"},
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(post_payload)

    stop_payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    code = intercept_stop(stop_payload)
    assert code == 0
    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert res.get("decision") == "continue"
    assert "MUST be stateless" in res.get("reason", "")


def test_is_tdd_test_path_matching_patterns_returns_true() -> None:
    """Return True for test file paths matching TDD test patterns."""
    assert is_tdd_test_path("tests/test_foo.py") is True
    assert is_tdd_test_path("pkg/service_test.go") is True
    assert is_tdd_test_path("src/components/button.test.ts") is True
    assert is_tdd_test_path("src/components/button.spec.tsx") is True


def test_is_tdd_test_path_non_matching_patterns_returns_false() -> None:
    """Return False for production and configuration paths."""
    assert is_tdd_test_path("src/components/button.tsx") is False
    assert is_tdd_test_path("pkg/service.go") is False
    assert is_tdd_test_path("lib/core.py") is False
    assert is_tdd_test_path("pyproject.toml") is False


def test_is_tdd_production_path_source_files_returns_true(
    tmp_path: Path,
) -> None:
    """Return True for production source files under workspace."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    prod_file = workspace / "core.py"
    prod_file.write_text("x = 1\n", encoding="utf-8")
    assert is_tdd_production_path(str(prod_file), workspace) is True


def test_is_tdd_production_path_test_and_doc_files_returns_false(
    tmp_path: Path,
) -> None:
    """Return False for test files, doc files, and type definition files."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    test_file = workspace / "tests" / "test_core.py"
    assert is_tdd_production_path(str(test_file), workspace) is False
    doc_file = workspace / "README.md"
    assert is_tdd_production_path(str(doc_file), workspace) is False
    dts_file = workspace / "types.d.ts"
    assert is_tdd_production_path(str(dts_file), workspace) is False


def test_is_scaffolding_only_text_empty_stubs_returns_true() -> None:
    """Return True for empty function stubs and type declarations."""
    stub_python = "def compute_total(x: int) -> int:\n    pass\n"
    assert is_scaffolding_only_text(stub_python) is True
    stub_raises = (
        "def compute_total(x: int) -> int:\n    raise NotImplementedError\n"
    )
    assert is_scaffolding_only_text(stub_raises) is True


def test_is_scaffolding_only_text_business_logic_returns_false() -> None:
    """Return False for control flow and algorithmic implementation."""
    logic = (
        "def compute_total(x: int) -> int:\n"
        "    if x > 10:\n"
        "        return x * 2\n"
        "    return x\n"
    )
    assert is_scaffolding_only_text(logic) is False


def test_find_tdd_write_deny_reason_red_pending_without_auth_denies_logic_write(
    agy_workspace: Path,
) -> None:
    """Deny non-scaffolding writes when in red_pending_verification stage."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_pending_verification"
    persist_state(payload, state)

    prod_file = agy_workspace / "service.py"
    prod_file.write_text("# existing\n", encoding="utf-8")
    logic_code = "def calc():\n    return 42\n"
    reason = find_tdd_write_deny_reason(payload, str(prod_file), logic_code)
    assert reason is not None
    assert "202(a)(1)" in reason
