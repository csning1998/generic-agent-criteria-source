"""Behavioral tests for TDD gate diff checks, scaffolding, and linters."""

from __future__ import annotations

from pathlib import Path

import pytest
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.state_machine import record_tdd_post_tool
from engineering_principles.tdd.tokens import is_non_behavioral_tool_edit
from engineering_principles.tdd.tokens import is_scaffolding_only_text


def _agy_payload(workspace: Path) -> dict[str, object]:
    return {
        "workspacePaths": [str(workspace)],
        "conversationId": "conv-tdd-gate-test",
    }


def test_is_scaffolding_only_text_rejects_python_apostrophe_comment() -> None:
    """Apostrophes inside # comments MUST NOT hide subsequent control flow."""
    fragment = "# Don't retry\n    if n > 3:\n        return None"
    assert is_scaffolding_only_text(fragment) is False


@pytest.mark.parametrize(
    "cmd",
    [
        "gofmt -l ./pkg/issuedtokens",
        "goimports -l ./pkg/issuedtokens",
    ],
)
def test_record_tdd_post_tool_bare_gofmt_does_not_verify_lint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cmd: str,
) -> None:
    """Bare gofmt or goimports exits 0 and MUST NOT mark lint verified."""
    monkeypatch.setenv(
        "ENGINEERING_PRINCIPLES_STATE_DIR", str(tmp_path / "state")
    )
    payload = _agy_payload(tmp_path)
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    state["tdd_lint_verified"] = False
    persist_state(payload, state)

    record_tdd_post_tool(payload, "runcommand", "", cmd)
    assert load_state(payload)["tdd_lint_verified"] is False


def test_is_non_behavioral_tool_edit_uses_surrounding_file_context(
    tmp_path: Path,
) -> None:
    """Edits inside string literals MUST NOT pass as comment-only edits."""
    py_file = tmp_path / "query.py"
    py_file.write_text(
        "def run(cursor):\n"
        "    cursor.execute(\n"
        '        """DELETE FROM t"""\n'
        "    )\n",
        encoding="utf-8",
    )
    assert (
        is_non_behavioral_tool_edit(
            str(py_file),
            {
                "old_string": '        """DELETE FROM t"""',
                "new_string": '        """DROP TABLE t"""',
            },
        )
        is False
    )

    go_file = tmp_path / "msg.go"
    go_file.write_text(
        "package p\nvar s = `\n// keep\n`\n",
        encoding="utf-8",
    )
    assert (
        is_non_behavioral_tool_edit(
            str(go_file),
            {"old_string": "// keep", "new_string": "// drop"},
        )
        is False
    )
