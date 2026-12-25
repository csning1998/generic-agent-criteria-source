"""Tests split from tests/test_cursor_hooks.py."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest
from cursor_support import _cursor_context
from cursor_support import gate_check
from cursor_support import post_write_review


def test_resolve_state_directory_uses_cursor_tree_when_unoverridden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An unset STATE_DIR follows the materialized adapter, not argv."""
    monkeypatch.setattr(gate_check, "STATE_DIR", None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(sys, "argv", ["hooks/gate-check.py"])
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.cursor/hooks/gate-check.py"
    )
    assert (
        gate_check.resolve_state_directory()
        == tmp_path / "runtime" / "cursor-gate-state"
    )
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.claude/hooks/gate-check.py"
    )
    assert (
        gate_check.resolve_state_directory()
        == tmp_path / "runtime" / "claude-gate-state"
    )


@pytest.mark.parametrize("module", [gate_check, post_write_review])
def test_resolve_state_directory_falls_back_to_cache_without_runtime_dir(
    module, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A missing XDG_RUNTIME_DIR selects XDG_CACHE_HOME instead of /tmp."""
    monkeypatch.setattr(module, "STATE_DIR", None)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(
        module, "__file__", "/tmp/home/.claude/hooks/gate-check.py"
    )
    assert (
        module.resolve_state_directory()
        == tmp_path / "cache" / "claude-gate-state"
    )


@pytest.mark.parametrize("module", [gate_check, post_write_review])
def test_record_surfaced_scenario_rejects_state_root_of_another_user(
    module, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A state root owned by another UID never accepts a marker."""
    root = tmp_path / "gate-state"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(module, "STATE_DIR", root)
    real_uid = os.getuid()
    monkeypatch.setattr(module.os, "getuid", lambda: real_uid + 1)
    with pytest.raises(PermissionError):
        module.record_surfaced_scenario("session-1", "markdown")
    assert not (root / "session-1").exists()


def test_emit_cursor_uses_additional_context(cursor_post_write, capsys) -> None:
    """Cursor postToolUse returns flat additional_context only."""
    cursor_post_write.emit("register finding")
    assert _cursor_context(capsys.readouterr().out) == "register finding"


def test_post_write_normalize_maps_cursor_write_fields(
    cursor_post_write,
) -> None:
    """Post-write accepts the same Cursor Write aliases as gate-check."""
    mapped = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "Write",
            "arguments": {
                "path": "/tmp/sample.py",
                "contents": "x = 1\n",
            },
        }
    )
    assert mapped["tool_name"] == "Write"
    assert mapped["session_id"] == "conv-1"
    assert mapped["tool_input"]["file_path"] == "/tmp/sample.py"
    assert mapped["tool_input"]["content"] == "x = 1\n"


def test_post_write_flags_register_on_cursor_write_envelope(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor Write maps onto the same register pass Claude Post uses."""
    bare = "it"
    target = tmp_path / "sample.py"
    contents = "# " + bare + " does something\nx = 1\n"
    target.write_text(contents)
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "Write",
            "arguments": {
                "path": str(target),
                "contents": contents,
            },
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "bare pronoun" in context
    assert "VIOLATION" in context


def test_post_write_flags_register_from_on_disk_after_str_replace(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """After StrReplace, register reads on-disk text, not new_string alone."""
    bare = "it"
    target = tmp_path / "sample.py"
    target.write_text("x = 1  # explains " + bare + "\n")
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "StrReplace",
            "arguments": {
                "path": str(target),
                "old_string": "behavior",
                "new_string": bare,
            },
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "bare pronoun" in context


@pytest.mark.parametrize("tool_name", ["Write", "StrReplace", "TabWrite"])
def test_post_write_accepts_cursor_write_tool_names(
    cursor_post_write,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    tool_name: str,
) -> None:
    """Every Cursor write tool name runs the post-write register pass."""
    bare = "it"
    target = tmp_path / "sample.py"
    contents = "# " + bare + " does something\n"
    target.write_text(contents)
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": tool_name,
            "arguments": {
                "path": str(target),
                "contents": contents,
            },
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    assert "bare pronoun" in _cursor_context(capsys.readouterr().out)


def test_post_write_surfaces_scenario_load_on_clean_cursor_write(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Clean Cursor Write still gets scenario self-review context."""
    criteria = tmp_path / "criteria"
    references = criteria / "references"
    references.mkdir(parents=True, exist_ok=True)
    (criteria / "local-mutate.md").write_text(
        (
            "---\n"
            "id: local-mutate\n"
            "observables:\n"
            '    path_glob: ["*.py"]\n'
            "load:\n"
            "    - references/401-e-g_Style_and_Markings.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (references / "401-e-g_Style_and_Markings.md").write_text(
        "style L2 body\n", encoding="utf-8"
    )
    monkeypatch.setattr(cursor_post_write, "CRITERIA_DIR", criteria)
    target = tmp_path / "clean.py"
    contents = "# The pointer resolves to a value which the caller must free.\n"
    target.write_text(contents)
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "Write",
            "arguments": {"path": str(target), "contents": contents},
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "Post-write self-review" in context
    assert "style L2 body" in context


def test_resolve_state_directory_follows_cursor_hooks_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Unset post-write STATE_DIR follows the Cursor materialized path."""
    monkeypatch.setattr(post_write_review, "STATE_DIR", None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(
        post_write_review,
        "__file__",
        "/tmp/home/.cursor/hooks/post-write-review.py",
    )
    assert (
        post_write_review.resolve_state_directory()
        == tmp_path / "runtime" / "cursor-gate-state"
    )


def test_cursor_pre_allows_bare_pronoun_comment(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Pre allows a bare-pronoun comment; Post register catches it after."""
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    monkeypatch.setattr(gate_check, "CRITERIA_DIR", tmp_path / "criteria")
    (tmp_path / "criteria").mkdir()
    target = tmp_path / "sample.py"
    target.write_text("result = calc()  # explains behavior\n")
    payload = gate_check.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "StrReplace",
            "arguments": {
                "path": str(target),
                "old_string": "behavior",
                "new_string": "it",
            },
        }
    )
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios=[])
    out = json.loads(capsys.readouterr().out)
    assert out == {"permission": "allow"}


def test_cursor_hard_denies_force_push(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor Pre still hard-denies force push with no ask card."""
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    payload = {
        "session_id": "conv-1",
        "tool_input": {"command": "git push --force origin HEAD"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios=[])
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"
    assert (
        "force" in out["user_message"].lower()
        or "force" in out["agent_message"].lower()
    )


def test_cursor_hard_denies_rm_rf(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor Pre hard-denies rm -rf."""
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    payload = {
        "session_id": "conv-1",
        "tool_input": {"command": "rm -rf /tmp/demo"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios=[])
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"


def test_cursor_denies_notebook_write(
    cursor_argv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor Pre denies disk mutation of .ipynb."""
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    monkeypatch.setattr(gate_check, "CRITERIA_DIR", tmp_path / "criteria")
    (tmp_path / "criteria").mkdir()
    payload = gate_check.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "Write",
            "arguments": {
                "path": str(tmp_path / "note.ipynb"),
                "contents": "{}",
            },
        }
    )
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios=[])
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"
    assert "notebook" in out["user_message"].lower()
