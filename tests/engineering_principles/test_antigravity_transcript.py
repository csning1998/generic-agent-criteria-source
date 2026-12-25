"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

from pathlib import Path

import pytest
from agy_support import _agy_payload
from engineering_principles.dispatch import intercept_post_tool_use
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.state_machine import find_tdd_stop_block_reason
from engineering_principles.tdd.state_machine import find_tdd_write_deny_reason
from engineering_principles.tdd.state_machine import record_tdd_post_tool
from engineering_principles.tdd.tokens import is_non_behavioral_edit
from engineering_principles.tdd.tokens import is_scaffolding_only_text


def test_is_non_behavioral_edit_go_comments_and_strings() -> None:
    """Go comment rewrites match as non-behavioral while string diffs differ."""
    assert (
        is_non_behavioral_edit(
            "pkg/httprotate/httprotate.go",
            "// NewClient builds client for Vault.\nfunc New() {}\n",
            "// NewClient constructs a Vault client.\nfunc New() {}\n",
        )
        is True
    )
    assert (
        is_non_behavioral_edit(
            "pkg/httprotate/httprotate.go",
            "/* old comment */\nfunc New() {}\n",
            "/* new comment */\nfunc New() {}\n",
        )
        is True
    )
    assert (
        is_non_behavioral_edit(
            "pkg/httprotate/httprotate.go",
            'url := "https://a.example/path"\n',
            'url := "https://b.example/path"\n',
        )
        is False
    )
    assert (
        is_non_behavioral_edit(
            "pkg/httprotate/httprotate.go",
            "return nil\n",
            "return err\n",
        )
        is False
    )


def test_is_non_behavioral_edit_python_comments_and_docstrings() -> None:
    """Python comment and docstring rewrites normalize equal unlike strings."""
    assert (
        is_non_behavioral_edit(
            "pkg/app.py",
            'def run():\n    """Old doc."""\n    # old note\n    return 1\n',
            'def run():\n    """New doc."""\n    # new note\n    return 1\n',
        )
        is True
    )
    assert (
        is_non_behavioral_edit(
            "pkg/app.py",
            '    "alpha"',
            '    "beta"',
        )
        is False
    )
    assert (
        is_non_behavioral_edit(
            "pkg/app.py",
            "    return 1\n",
            "    return 2\n",
        )
        is False
    )


def test_is_non_behavioral_edit_typescript_comments_and_code() -> None:
    """TypeScript comment rewrites normalize equal while code diffs differ."""
    assert (
        is_non_behavioral_edit(
            "src/app.ts",
            "/* old block */\nexport const v = 1;\n",
            "// single line\nexport const v = 1;\n",
        )
        is True
    )
    assert (
        is_non_behavioral_edit(
            "src/app.ts",
            "export const v = 1;\n",
            "export const v = 2;\n",
        )
        is False
    )


def test_record_tdd_post_tool_comment_only_test_edit_keeps_idle_stage(
    agy_workspace: Path,
) -> None:
    """Comment-only edits on test files leave tdd_stage at idle."""
    go_test = agy_workspace / "pkg" / "httprotate_test.go"
    go_test.parent.mkdir(parents=True, exist_ok=True)
    go_test.write_text("// doc\nfunc TestA(t *testing.T) {}\n", "utf-8")

    go_payload = _agy_payload(
        "edit_file",
        {
            "Path": str(go_test),
            "Target": "// doc for A",
            "Replacement": "// doc covering A",
        },
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(go_payload)
    assert load_state(go_payload)["tdd_stage"] == "idle"

    py_test = agy_workspace / "tests" / "test_mod.py"
    py_test.parent.mkdir(parents=True, exist_ok=True)
    py_test.write_text("def test_x():\n    assert True\n", "utf-8")
    py_payload = _agy_payload(
        "replace_file_content",
        {
            "TargetFile": str(py_test),
            "TargetContent": "# old note",
            "ReplacementContent": "# new note",
        },
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(py_payload)
    assert load_state(py_payload)["tdd_stage"] == "idle"


def test_find_tdd_write_deny_reason_go_comment_edit_during_red_returns_none(
    agy_workspace: Path,
) -> None:
    """Allow Go comment-only edits containing 'for' during red TDD stages."""
    go_prod = agy_workspace / "pkg" / "httprotate" / "httprotate.go"
    go_prod.parent.mkdir(parents=True, exist_ok=True)
    go_prod.write_text("// old\npackage httprotate\n", encoding="utf-8")

    for stage in ("red_pending_verification", "red_verified"):
        payload = _agy_payload(
            "edit_file",
            {
                "Path": str(go_prod),
                "Target": "// Package httprotate for rotation.",
                "Replacement": "// Package httprotate handles rotation.",
            },
            workspace_paths=[str(agy_workspace)],
        )
        state = load_state(payload)
        state["tdd_stage"] = stage
        persist_state(payload, state)

        reason = find_tdd_write_deny_reason(
            payload,
            str(go_prod),
            "// Package httprotate handles rotation.",
            before="// Package httprotate for rotation.",
        )
        assert reason is None


def test_is_scaffolding_only_text_go_comments_vs_control_flow() -> None:
    """Go comments mentioning keywords pass scaffolding while logic fails."""
    go_comment_only = (
        "// Package secretgen rotates secrets for services.\n"
        "func Generate() error {\n}\n"
    )
    assert is_scaffolding_only_text(go_comment_only) is True

    go_with_loop = (
        "func Generate(items []string) {\n"
        "    for _, item := range items {\n"
        "        _ = item\n"
        "    }\n"
        "}\n"
    )
    assert is_scaffolding_only_text(go_with_loop) is False


def test_record_tdd_post_tool_supplemental_passing_test_transitions_to_idle(
    agy_workspace: Path,
) -> None:
    """Passing boundary test + go vet transitions cleanly back to idle."""
    go_test = agy_workspace / "pkg" / "issuedtokens" / "sonarqube_test.go"
    go_test.parent.mkdir(parents=True, exist_ok=True)
    go_test.write_text("package issuedtokens\n", encoding="utf-8")

    edit_payload = _agy_payload(
        "edit_file",
        {
            "Path": str(go_test),
            "Target": "func TestBoundary(t *testing.T) {}",
            "Replacement": (
                "func TestBoundary(t *testing.T) { if 1 != 1 { t.Fail() } }"
            ),
        },
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(edit_payload)
    assert load_state(edit_payload)["tdd_stage"] == "red_pending_verification"

    record_tdd_post_tool(
        edit_payload, "runcommand", "", "go test ./pkg/issuedtokens"
    )
    mid = load_state(edit_payload)
    assert mid["tdd_stage"] == "green_verified"

    block_before_vet = find_tdd_stop_block_reason(edit_payload)
    assert block_before_vet is not None
    assert "202(d)" in block_before_vet

    record_tdd_post_tool(
        edit_payload, "runcommand", "", "go vet ./pkg/issuedtokens"
    )
    final = load_state(edit_payload)
    assert final["tdd_stage"] == "idle"
    assert find_tdd_stop_block_reason(edit_payload) is None


@pytest.mark.parametrize(
    "linter_cmd",
    [
        "go vet ./pkg/issuedtokens",
        "golangci-lint run ./pkg/issuedtokens",
    ],
)
def test_record_tdd_post_tool_go_linters_clear_stop_block_in_red_verified(
    agy_workspace: Path,
    linter_cmd: str,
) -> None:
    """Go static checks set tdd_lint_verified and satisfy § 202(d) Stop."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    state["tdd_lint_verified"] = False
    persist_state(payload, state)

    record_tdd_post_tool(payload, "runcommand", "", linter_cmd)
    updated = load_state(payload)
    assert updated["tdd_lint_verified"] is True
    assert find_tdd_stop_block_reason(payload) is None


def test_record_tdd_command_compound_go_vet_and_test_failure() -> None:
    """Compound go vet && go test isolates Go test failure vs vet failure."""
    from engineering_principles.tdd.commands import record_tdd_command

    red_state = {
        "tdd_stage": "red_pending_verification",
        "tdd_lint_verified": False,
    }
    go_test_fail_out = (
        "--- FAIL: TestRun (0.00s)\nFAIL\texample.com/pkg\t0.002s\n"
    )
    record_tdd_command(
        red_state,
        "go vet ./... && go test ./...",
        True,
        "red_pending_verification",
        output_text=go_test_fail_out,
    )
    assert red_state["tdd_lint_verified"] is True
    assert red_state["tdd_stage"] == "red_verified"

    vet_fail_state = {
        "tdd_stage": "red_pending_verification",
        "tdd_lint_verified": True,
    }
    go_vet_fail_out = "# example.com/pkg\n./a.go:10:2: vet: unreachable code\n"
    record_tdd_command(
        vet_fail_state,
        "go vet ./... && go test ./...",
        True,
        "red_pending_verification",
        output_text=go_vet_fail_out,
    )
    assert vet_fail_state["tdd_lint_verified"] is False
    assert vet_fail_state["tdd_stage"] == "red_pending_verification"
