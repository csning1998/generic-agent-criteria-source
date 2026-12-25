"""Tests split from tests/test_claude_hooks.py."""

from __future__ import annotations

import json

import pytest
from claude_support import _edit_payload
from claude_support import _run_main_and_capture
from claude_support import gate_check
from claude_support import post_write_review


def test_intercept_edit_write_denies_ipynb_and_leaves_no_file_on_disk(
    tmp_path, capsys
) -> None:
    """notebook.md is a hard policy: deny fires before the target ever exists.

    A PreToolUse deny means the harness never invokes the underlying
    Edit/Write call. The target path therefore remains absent. Moving the
    notebook check to PostToolUse would leave a dirty file on disk before
    any content review could run.
    """
    target = tmp_path / "analysis.ipynb"
    payload = {
        "session_id": "s1",
        "tool_input": {"file_path": str(target), "content": "{}"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios=[])
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "notebook" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert not target.exists()


def test_gate_check_deny_and_allow_remain_pretooluse(capsys) -> None:
    """gate-check.py decisions must never contain a PostToolUse event name."""
    with pytest.raises(SystemExit):
        gate_check.emit_deny("reason")
    deny_out = json.loads(capsys.readouterr().out)
    assert deny_out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"

    with pytest.raises(SystemExit):
        gate_check.emit_allow()
    allow_out = json.loads(capsys.readouterr().out)
    assert allow_out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"


def test_post_write_review_emit_remains_posttooluse(capsys) -> None:
    """The counterpart reviewer must remain labeled PostToolUse, never Pre."""
    post_write_review.emit("finding")
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"


def test_emit_deduplicates_identical_content_within_a_session(capsys) -> None:
    """A repeat additionalContext string in one session prints only once."""
    post_write_review.emit("same finding", session_id="s1")
    first = capsys.readouterr().out
    post_write_review.emit("same finding", session_id="s1")
    second = capsys.readouterr().out
    assert first != ""
    assert second == ""


def test_emit_does_not_dedupe_across_sessions(capsys) -> None:
    """The fingerprint is scoped per session_id, not shared globally."""
    post_write_review.emit("same finding", session_id="s1")
    capsys.readouterr()
    post_write_review.emit("same finding", session_id="s2")
    assert capsys.readouterr().out != ""


def test_main_flags_bare_pronoun_in_markdown_prose(
    tmp_path, monkeypatch
) -> None:
    """A bare-pronoun violation in ordinary .md prose is now caught."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text("Retrying " + bare + " fixes the flaky case.\n")
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" in out


def test_main_flags_bare_pronoun_in_markdown_heading(
    tmp_path, monkeypatch
) -> None:
    """A markdown heading is prose too, and is scanned like any other line."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text("# Retrying " + bare + " fixes the flaky case\n")
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" in out


def test_main_skips_markdown_frontmatter(tmp_path, monkeypatch) -> None:
    """YAML frontmatter is not prose and remains outside the register scan."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text(
        "---\n" + "id: " + bare + "\n" + "---\n" + "Body text is clean here.\n"
    )
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" not in out


def test_main_skips_markdown_fenced_code(tmp_path, monkeypatch) -> None:
    """A fenced code sample is excluded from the register scan as non-prose."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text(
        "Body text is clean here.\n\n"
        "```python\n"
        "x = " + bare + "  # " + bare + " does something\n"
        "```\n"
    )
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" not in out


def test_main_ignores_non_write_tool_calls(monkeypatch, capsys) -> None:
    """A non-Edit/Write tool_name, such as a dialogue-only tool, is a no-op."""
    import io

    payload = {
        "tool_name": "AskUserQuestion",
        "session_id": "s1",
        "tool_input": {"file_path": "/tmp/should-not-matter.md"},
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    post_write_review.main()
    assert capsys.readouterr().out == ""
