"""Regression tests for skill-module statelessness."""

from __future__ import annotations

from pathlib import Path

import pytest


_UUID = "collection://aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

_SKILLS_ROOT = Path(__file__).resolve().parents[2] / "skills"


def _write_payload(
    tmp_path: Path,
    rel: str,
    content: str,
    tool: str = "write",
) -> dict:
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    return {
        "hookEventName": "PreToolUse",
        "sessionId": "stateless-session",
        "workspaceRoot": str(tmp_path),
        "cwd": str(tmp_path),
        "toolName": tool,
        "toolInput": {
            "file_path": str(target),
            "content": content,
        },
    }


def _bash_payload(tmp_path: Path, command: str) -> dict:
    return {
        "hookEventName": "PreToolUse",
        "sessionId": "stateless-session",
        "workspaceRoot": str(tmp_path),
        "cwd": str(tmp_path),
        "toolName": "run_terminal_command",
        "toolInput": {"command": command},
    }


def _session_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "ENGINEERING_PRINCIPLES_STATE_DIR", str(tmp_path / "state")
    )
    monkeypatch.setenv("GROK_SESSION_ID", "stateless-session")
    monkeypatch.setenv("GROK_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.delenv("ENGINEERING_PRINCIPLES_HOOK", raising=False)


def _resolved_module(tmp_path: Path) -> str:
    return str((tmp_path / "skills/skill-module-demo/SKILL.md").resolve())
