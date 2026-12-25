"""Tests split from tests/test_cursor_hooks.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cursor_support import _approve_transcript
from cursor_support import _assert_cursor_external_write_denied
from cursor_support import _external_write_scenarios
from cursor_support import _phrase_transcript
from cursor_support import gate_check


@pytest.mark.parametrize(
    "tool_name",
    [
        "MCP: plugin-gitlab-GitLab-save_note",
        "MCP: plugin-gitlab-GitLab-create_issue",
        "MCP: plugin-gitlab-GitLab-accept_merge_request",
        "MCP: plugin-github-github-create_pull_request",
        "MCP: plugin-github-github-merge_pull_request",
        "MCP: plugin-github-github-add_issue_comment",
    ],
)
def test_cursor_mcp_write_markers_deny(
    cursor_argv,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    tool_name: str,
) -> None:
    """Named GitLab/GitHub MCP writes deny under Cursor when unauthorized."""
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    assert gate_check.is_cursor_mcp_external_write(tool_name) is True
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(tmp_path / "missing-transcript.jsonl"),
    }
    with pytest.raises(SystemExit):
        gate_check.require_exec_phrase(payload, f"MCP tool '{tool_name}'")
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_cursor_git_push_denies_without_native_signal(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Git push (non-force) denies on Cursor without a native signal."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    payload = {
        "session_id": "conv-1",
        "transcript_path": "",
        "tool_input": {"command": "git push origin HEAD"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_cursor_glab_write_denies_without_transcript(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor with no transcript denies without AskUserQuestion."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(tmp_path / "missing-transcript.jsonl"),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    _assert_cursor_external_write_denied(out)
    assert "external-write.md" in out["user_message"]


def test_cursor_glab_write_denies_on_empty_transcript_path(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """An empty transcript_path string must not read Path('.') as a file."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    assert (
        gate_check.extract_latest_user_prompt(
            gate_check.load_transcript_events("")
        )
        == ""
    )
    payload = {
        "session_id": "conv-1",
        "transcript_path": "",
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_cursor_glab_write_denies_on_null_transcript_path(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A null transcript_path must not reach the Claude phrase parser."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    payload = {
        "session_id": "conv-1",
        "transcript_path": None,
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_cursor_role_user_approve_does_not_authorize(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor JSONL role=user Approve text must not authorize a write."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    path = tmp_path / "cursor-role.jsonl"
    event = {
        "role": "user",
        "message": {"content": [{"type": "text", "text": "Approve"}]},
    }
    path.write_text(json.dumps(event) + "\n", encoding="utf-8")
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(path),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_claude_glab_write_denies_without_transcript(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Claude without a phrase still denies and names AskUserQuestion."""
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.claude/hooks/gate-check.py"
    )
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    payload = {
        "session_id": "s1",
        "transcript_path": str(tmp_path / "missing-transcript.jsonl"),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    decision = out["hookSpecificOutput"]["permissionDecision"]
    assert decision == "deny"
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert "AskUserQuestion" in reason
    assert out.get("permission") != "ask"


def test_cursor_deny_transcript_still_denies(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A Claude Deny tool_result label does not authorize Cursor."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    transcript = _phrase_transcript(tmp_path, "Deny")
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(transcript),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_claude_deny_transcript_still_denies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Claude Deny in the questionnaire still requires AskUserQuestion."""
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.claude/hooks/gate-check.py"
    )
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    transcript = _phrase_transcript(tmp_path, "Deny")
    payload = {
        "session_id": "s1",
        "transcript_path": str(transcript),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "AskUserQuestion" in reason


def test_cursor_claude_approve_transcript_does_not_authorize(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A Claude JSONL Approve tool_result must not authorize Cursor."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    transcript = _approve_transcript(tmp_path)
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(transcript),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_cursor_approve_second_call_still_denies(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A Claude Approve transcript must not open the Cursor retry path."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    transcript = _approve_transcript(tmp_path)
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(transcript),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    capsys.readouterr()
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_claude_approve_second_call_allows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Claude Approve plus injection retry allows on the second call."""
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.claude/hooks/gate-check.py"
    )
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    transcript = _approve_transcript(tmp_path)
    payload = {
        "session_id": "s1",
        "transcript_path": str(transcript),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    capsys.readouterr()
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


@pytest.mark.parametrize(
    "phrase",
    ["去執行", "跑這個", "請執行", "執行吧"],
)
def test_chinese_exec_phrase_does_not_authorize_cursor(
    cursor_argv,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    phrase: str,
) -> None:
    """Claude JSONL Chinese phrases must not authorize Cursor."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    transcript = _phrase_transcript(tmp_path, phrase)
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(transcript),
        "tool_input": {"command": "glab api --method POST projects/x/notes"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))


def test_cursor_readonly_glab_allows_without_ask(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Readonly glab queries remain allow-listed under Cursor."""
    scenarios = _external_write_scenarios(tmp_path, monkeypatch)
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(tmp_path / "missing-transcript.jsonl"),
        "tool_input": {"command": "glab api projects/x"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    assert out == {"permission": "allow"}


def test_cursor_mcp_save_note_denies(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor MCP GitLab note writes deny without a native signal."""
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    tool_name = "MCP: plugin-gitlab-GitLab-save_note"
    assert gate_check.is_cursor_mcp_external_write(tool_name) is True
    payload = {
        "session_id": "conv-1",
        "transcript_path": str(tmp_path / "missing-transcript.jsonl"),
    }
    with pytest.raises(SystemExit):
        gate_check.require_exec_phrase(payload, f"MCP tool '{tool_name}'")
    _assert_cursor_external_write_denied(json.loads(capsys.readouterr().out))
