"""Regression tests for Cursor skill_module_gate security findings."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from cursor_support import _load


@pytest.mark.parametrize("raw_stdin", ["{bad json", "null", "[]", "42"])
def test_skill_module_gate_fails_closed_on_invalid_json(
    raw_stdin: str, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Malformed or non-object JSON must deny instead of crash or allow."""
    skill = _load(
        "cursor_skill_module_gate_invalid_json",
        "hooks/adapters/cursor/skill_module_gate.py",
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(raw_stdin))
    skill.main()
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"


def test_skill_module_gate_denies_symlink_and_relative_module_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Symlink and relative writes targeting skill-module-* must be gated."""
    skill = _load(
        "cursor_skill_module_gate_resolve",
        "hooks/adapters/cursor/skill_module_gate.py",
    )
    mod_dir = tmp_path / "skill-module-demo"
    mod_dir.mkdir()
    target = mod_dir / "run.py"
    target.write_text("", encoding="utf-8")
    symlink = tmp_path / "alias.py"
    symlink.symlink_to(target)

    payload_sym = {
        "hook_event_name": "preToolUse",
        "conversation_id": "conv-1",
        "toolName": "Write",
        "arguments": {
            "path": str(symlink),
            "contents": 'HOME = "/home/csning1998/data"\n',
        },
        "workspace_roots": [str(tmp_path)],
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload_sym)))
    skill.main()
    out_sym = json.loads(capsys.readouterr().out)
    assert out_sym["permission"] == "deny"

    monkeypatch.chdir(mod_dir)
    payload_rel = {
        "hook_event_name": "preToolUse",
        "conversation_id": "conv-2",
        "toolName": "Write",
        "arguments": {
            "path": "run.py",
            "contents": 'HOME = "/home/csning1998/data"\n',
        },
        "workspace_roots": [str(tmp_path)],
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload_rel)))
    skill.main()
    out_rel = json.loads(capsys.readouterr().out)
    assert out_rel["permission"] == "deny"
