"""Regression tests for Claude PreToolUse and envelope security findings."""

from __future__ import annotations

import pytest
from claude_support import _run_intercept_bash
from claude_support import gate_check


def test_extract_latest_user_prompt_ignores_non_ask_tool_result() -> None:
    """Only AskUserQuestion tool_result blocks may authorize execution."""
    events_bash = [
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu_bash",
                        "name": "Bash",
                    }
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu_bash",
                        "content": "Approve",
                    }
                ]
            },
        },
    ]
    assert "Approve" not in gate_check.extract_latest_user_prompt(events_bash)

    events_ask = [
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "tu_ask",
                        "name": "AskUserQuestion",
                    }
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu_ask",
                        "content": "Approve",
                    }
                ]
            },
        },
    ]
    assert "Approve" in gate_check.extract_latest_user_prompt(events_ask)


_EXT_WRITE_META = {
    "id": "external-write",
    "command_prefix": ["git ", "glab ", "gh "],
    "command_glob": ["git push", "git commit"],
    "readonly_command_glob": ["git status", "git log", "git diff"],
}


@pytest.mark.parametrize(
    "command",
    [
        "git status && gh api -X DELETE /repos/org/repo",
        'git status && git "push" origin main',
        "git status && git  push origin main",
    ],
)
def test_intercept_bash_blocks_smuggled_external_write(
    command: str, capsys
) -> None:
    """Chained or quoted write commands must not hit readonly allowlist."""
    payload = {
        "session_id": "s1",
        "transcript_path": "",
        "tool_input": {"command": command},
    }
    out = _run_intercept_bash(payload, [_EXT_WRITE_META], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_intercept_bash_allows_chained_readonly_commands(capsys) -> None:
    """Chained commands where every segment is read-only remain allowed."""
    payload = {
        "session_id": "s1",
        "transcript_path": "",
        "tool_input": {"command": "git status && git diff"},
    }
    out = _run_intercept_bash(payload, [_EXT_WRITE_META], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


@pytest.mark.parametrize(
    "command",
    [
        'podman run -v "/etc":/mnt:Z alpine',
        'podman run -v "/tmp/my dir:/mnt:Z" alpine',
        "podman run -v /etc:/mnt:'Z' alpine",
    ],
)
def test_quoted_and_spaced_volume_relabel_and_bind_denied(command: str) -> None:
    """Quoted or spaced mount specs must still trigger SELinux bans."""
    assert gate_check.has_selinux_relabel_mount(command) is True
    assert gate_check.has_host_bind_mount(command) is True


@pytest.mark.parametrize(
    "command",
    [
        'git commit "--no-verify" -m "msg"',
        "git push '--no-verify'",
    ],
)
def test_quoted_no_verify_flag_triggers_hook_bypass_guard(command: str) -> None:
    """Quoted --no-verify must not evade git hook bypass detection."""
    assert gate_check.has_git_hook_bypass(command) is True


@pytest.mark.parametrize(
    "command",
    [
        "git push origin main --force",
        "git push origin -f",
        "rm -fr /tmp/example",
        "rm -r -f /tmp/example",
    ],
)
def test_reordered_and_split_hard_deny_commands_blocked(command: str) -> None:
    """Reordered force-push and split rm flags must still be hard-denied."""
    assert gate_check.find_shell_ban_reason(command) is not None
