"""Regression tests for MR !45 Batch 2: TDD state and planning paths."""

from __future__ import annotations

from pathlib import Path

import pytest
from engineering_principles.gates.planning import inspect_planning_status
from engineering_principles.tdd import KEY_LINT_VERIFIED
from engineering_principles.tdd import KEY_MODIFIED_TESTS
from engineering_principles.tdd import KEY_PROD_MUTATED_IN_GREEN
from engineering_principles.tdd import KEY_STAGE
from engineering_principles.tdd import KEY_TESTS_PASSED_IN_GREEN
from engineering_principles.tdd import STAGE_GREEN_AUTHORIZED
from engineering_principles.tdd import STAGE_GREEN_VERIFIED
from engineering_principles.tdd import STAGE_RED_VERIFIED
from engineering_principles.tdd.commands import _record_compound_tdd_failure
from engineering_principles.tdd.tokens import is_scaffolding_only_text


def test_compound_failure_in_green_authorized_keeps_stage_and_tests() -> None:
    """Test failure must record before linter pass in green_authorized."""
    state = {
        KEY_STAGE: STAGE_GREEN_AUTHORIZED,
        KEY_PROD_MUTATED_IN_GREEN: True,
        KEY_TESTS_PASSED_IN_GREEN: True,
        KEY_LINT_VERIFIED: False,
        KEY_MODIFIED_TESTS: ["tests/test_a.py"],
    }
    _record_compound_tdd_failure(
        state,
        STAGE_GREEN_AUTHORIZED,
        "All checks passed!\n1 failed",
        "ruff check . && pytest",
    )
    assert state[KEY_STAGE] == STAGE_GREEN_AUTHORIZED
    assert state[KEY_TESTS_PASSED_IN_GREEN] is False
    assert state[KEY_LINT_VERIFIED] is True
    assert state[KEY_MODIFIED_TESTS] == ["tests/test_a.py"]


def test_compound_failure_in_green_verified_preserves_modified_tests() -> None:
    """Test failure must transition to red_verified without clearing tests."""
    state = {
        KEY_STAGE: STAGE_GREEN_VERIFIED,
        KEY_LINT_VERIFIED: False,
        KEY_MODIFIED_TESTS: ["tests/test_a.py"],
    }
    _record_compound_tdd_failure(
        state,
        STAGE_GREEN_VERIFIED,
        "All checks passed!\n1 failed",
        "ruff check . && pytest",
    )
    assert state[KEY_STAGE] == STAGE_RED_VERIFIED
    assert state[KEY_MODIFIED_TESTS] == ["tests/test_a.py"]


def test_indented_multiline_python_assignment_is_not_scaffolding() -> None:
    """Indented behavioral lines must fail scaffolding detection."""
    fragment = "    x = compute(a)\n    y = x + 1\n"
    assert is_scaffolding_only_text(fragment, path="service.py") is False
    assert is_scaffolding_only_text("    pass\n", path="service.py") is True


def test_inspect_planning_status_matches_symlink_and_relative_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Planning reads via symlinked workspace or relative path must match."""
    real_ws = tmp_path / "real_ws"
    planning = real_ws / "planning"
    planning.mkdir(parents=True)
    (planning / "decisions.md").write_text("decisions\n", encoding="utf-8")
    (planning / "architecture.md").write_text("arch\n", encoding="utf-8")

    sym_ws = tmp_path / "sym_ws"
    sym_ws.symlink_to(real_ws)

    status_sym = inspect_planning_status(
        {"workspaceRoot": str(sym_ws)},
        {
            "read_paths": [
                str(sym_ws / "planning" / "decisions.md"),
                str(sym_ws / "planning" / "architecture.md"),
            ]
        },
    )
    assert status_sym["decisions_read"] is True
    assert status_sym["architecture_read"] is True

    monkeypatch.chdir(real_ws)
    status_rel = inspect_planning_status(
        {"workspaceRoot": str(real_ws)},
        {
            "read_paths": [
                "planning/decisions.md",
                "planning/architecture.md",
            ]
        },
    )
    assert status_rel["decisions_read"] is True
    assert status_rel["architecture_read"] is True
