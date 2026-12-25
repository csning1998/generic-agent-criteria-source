"""Tests split from tests/test_cursor_hooks.py."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from cursor_support import _load


def test_stop_output_ignores_non_assistant_transcript_lines(
    tmp_path: Path,
) -> None:
    """User and tool lines do not become the scanned assistant span."""
    stop = _load(
        "cursor_stop_output_scan_roles",
        "hooks/adapters/cursor/stop_output_scan.py",
    )
    transcript = tmp_path / "t.jsonl"
    lines = [
        json.dumps(
            {"role": "user", "message": {"content": "Ban — in user text."}}
        ),
        json.dumps(
            {
                "type": "tool",
                "message": {"role": "tool", "content": "tool — output"},
            }
        ),
        json.dumps(
            {
                "type": "user",
                "message": {
                    "role": "assistant",
                    "content": "Nested assistant role still counts.",
                },
            }
        ),
    ]
    transcript.write_text("\n".join(lines) + "\n", encoding="utf-8")
    text = stop.load_last_assistant_text(str(transcript))
    assert "Nested assistant role still counts." in text
    assert "Ban" not in text
    assert stop.find_assistant_output_ban(text) is None


def test_skill_module_gate_denies_baked_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor Pre denies a skill-module write that bakes an owner home path."""
    skill = _load(
        "cursor_skill_module_gate",
        "hooks/adapters/cursor/skill_module_gate.py",
    )
    target = tmp_path / "skill-module-demo" / "run.py"
    target.parent.mkdir()
    payload = {
        "hook_event_name": "preToolUse",
        "conversation_id": "conv-1",
        "toolName": "Write",
        "arguments": {
            "path": str(target),
            "contents": 'HOME = "/home/csning1998/data"\n',
        },
        "workspace_roots": [str(tmp_path)],
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    skill.main()
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"
    assert (
        "skill-module" in out["agent_message"].lower()
        or "stateless" in out["agent_message"].lower()
    )


def test_skill_module_gate_allows_unrelated_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor skill-module gate allows a write outside skill-module paths."""
    skill = _load(
        "cursor_skill_module_gate_allow",
        "hooks/adapters/cursor/skill_module_gate.py",
    )
    target = tmp_path / "src" / "main.py"
    target.parent.mkdir()
    payload = {
        "hook_event_name": "preToolUse",
        "conversation_id": "conv-1",
        "toolName": "Write",
        "arguments": {
            "path": str(target),
            "contents": "x = 1\n",
        },
        "workspace_roots": [str(tmp_path)],
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    skill.main()
    out = json.loads(capsys.readouterr().out)
    assert out == {"permission": "allow"}
