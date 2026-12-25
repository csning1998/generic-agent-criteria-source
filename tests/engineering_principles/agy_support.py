"""Tests for the Antigravity (AGY) hook adapter and drift gate."""

from __future__ import annotations

import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import pytest
from engineering_principles.dispatch import intercept_pre_tool_use


def _agy_payload(
    tool_name: str,
    tool_args: dict,
    *,
    conversation_id: str = "conv-agy-123",
    workspace_paths: list[str] | None = None,
    transcript_path: str = "/tmp/transcript_full.jsonl",
) -> dict:
    """Build an Antigravity PreToolUse payload shape."""
    return {
        "conversationId": conversation_id,
        "workspacePaths": workspace_paths or ["/home/user/project"],
        "transcriptPath": transcript_path,
        "artifactDirectoryPath": (
            "/home/user/.gemini/antigravity-ide/brain/conv-agy-123"
        ),
        "modelName": "gemini-2.5-pro",
        "stepIdx": 1,
        "toolCall": {
            "name": tool_name,
            "args": tool_args,
        },
    }


def _run_pre_tool_use(payload: dict) -> tuple[int, dict]:
    """Execute intercept_pre_tool_use and capture stdout JSON."""
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    output = json.loads(buf.getvalue()) if buf.getvalue().strip() else {}
    return code, output


def _write_transcript(transcript_path: Path, requests: list[str]) -> None:
    """Write synthetic user turns with USER_REQUEST tags to transcript."""
    lines = []
    for req in requests:
        lines.append(
            json.dumps(
                {
                    "type": "USER_INPUT",
                    "content": f"<USER_REQUEST>\n{req}\n</USER_REQUEST>",
                }
            )
        )
    transcript_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def agy_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate hook state directory and set up AGY workspace."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv(
        "ENGINEERING_PRINCIPLES_STATE_DIR", str(tmp_path / "state")
    )
    monkeypatch.delenv("GROK_SESSION_ID", raising=False)
    monkeypatch.delenv("GROK_WORKSPACE_ROOT", raising=False)
    monkeypatch.delenv("ENGINEERING_PRINCIPLES_HOOK", raising=False)
    monkeypatch.delenv("GROK_HOOK_EVENT", raising=False)
    return workspace
