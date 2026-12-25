"""Tests split from tests/test_cursor_hooks.py."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from cursor_support import _cursor_context
from cursor_support import _load
from cursor_support import gate_check
from cursor_support import post_write_review


def test_claude_mcp_save_note_is_not_gated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Claude leaves non-shell MCP tools outside the Cursor MCP gate."""
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.claude/hooks/gate-check.py"
    )
    assert (
        gate_check.is_cursor_mcp_external_write(
            "MCP: plugin-gitlab-GitLab-save_note"
        )
        is False
    )


def test_cursor_mcp_marker_rejects_longer_token_prefix(
    cursor_argv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A longer tool id containing a marker as a prefix is not a write gate."""
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.cursor/hooks/gate-check.py"
    )
    assert (
        gate_check.is_cursor_mcp_external_write("mcp__x__issue_write_lock")
        is False
    )
    assert (
        gate_check.is_cursor_mcp_external_write("mcp__github__issue_write")
        is True
    )


def test_cursor_register_flags_bare_so_without_modal() -> None:
    """401(d)/(f): spaced 'so' is banned even when no modal follows."""
    text = (
        "# The hyphenated form is restored "
        + "so"
        + " path segments remain covered."
    )
    violations = post_write_review.find_register_violations(text)
    assert any("bare escape-hatch 'so'" in v for v in violations)


def test_cursor_register_flags_md_bare_so_no_modal() -> None:
    """Markdown prose gets the same spaced-'so' ban via the virtual prefix."""
    text = (
        "The hyphenated form is restored "
        + "so"
        + " path segments remain covered."
    )
    violations = post_write_review.find_register_violations(
        text, is_markdown=True
    )
    assert any("bare escape-hatch 'so'" in v for v in violations)


def test_post_write_flags_register_on_markdown_prose(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor Post scans markdown prose with the same register as Claude."""
    bare = "it"
    target = tmp_path / "note.md"
    contents = "Retrying " + bare + " fixes the flaky case.\n"
    target.write_text(contents, encoding="utf-8")
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-md-prose",
            "toolName": "Write",
            "arguments": {"path": str(target), "contents": contents},
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "bare pronoun 'it'" in context


def test_post_write_flags_register_on_markdown_heading(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A markdown heading is prose and is scanned like any other line."""
    bare = "it"
    target = tmp_path / "note.md"
    contents = "# Retrying " + bare + " fixes the flaky case\n"
    target.write_text(contents, encoding="utf-8")
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-md-heading",
            "toolName": "Write",
            "arguments": {"path": str(target), "contents": contents},
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "bare pronoun 'it'" in context


def test_post_write_skips_markdown_frontmatter_register(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """YAML frontmatter remains outside the markdown register scan."""
    criteria = tmp_path / "criteria"
    references = criteria / "references"
    references.mkdir(parents=True, exist_ok=True)
    (criteria / "markdown.md").write_text(
        (
            "---\n"
            "id: markdown\n"
            "observables:\n"
            '    path_glob: ["*.md"]\n'
            "load:\n"
            "    - references/lang-md.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (references / "lang-md.md").write_text("md L2\n", encoding="utf-8")
    monkeypatch.setattr(cursor_post_write, "CRITERIA_DIR", criteria)
    bare = "it"
    target = tmp_path / "note.md"
    contents = "---\nid: " + bare + "\n---\nBody text is clean here.\n"
    target.write_text(contents, encoding="utf-8")
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-md-fm",
            "toolName": "Write",
            "arguments": {"path": str(target), "contents": contents},
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "bare pronoun 'it'" not in context
    assert "Post-write self-review" in context


def test_post_write_skips_markdown_fenced_code_register(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """A fenced code sample remains outside the markdown register scan."""
    criteria = tmp_path / "criteria"
    references = criteria / "references"
    references.mkdir(parents=True, exist_ok=True)
    (criteria / "markdown.md").write_text(
        (
            "---\n"
            "id: markdown\n"
            "observables:\n"
            '    path_glob: ["*.md"]\n'
            "load:\n"
            "    - references/lang-md.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (references / "lang-md.md").write_text("md L2\n", encoding="utf-8")
    monkeypatch.setattr(cursor_post_write, "CRITERIA_DIR", criteria)
    bare = "it"
    target = tmp_path / "note.md"
    contents = (
        "Body text is clean here.\n\n"
        "```python\n"
        "x = " + bare + "  # " + bare + " does something\n"
        "```\n"
    )
    target.write_text(contents, encoding="utf-8")
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-md-fence",
            "toolName": "Write",
            "arguments": {"path": str(target), "contents": contents},
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "bare pronoun 'it'" not in context
    assert "Post-write self-review" in context


def test_post_write_flags_escape_hatch_so_in_markdown(
    cursor_post_write, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Escape-hatch 'so' in markdown prose is a mechanical VIOLATION."""
    target = tmp_path / "merge-request.md"
    contents = "Register moves to PostToolUse so a write can land.\n"
    target.write_text(contents, encoding="utf-8")
    payload = cursor_post_write.normalize_payload(
        {
            "conversation_id": "conv-md-so",
            "toolName": "Write",
            "arguments": {"path": str(target), "contents": contents},
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    cursor_post_write.main()
    context = _cursor_context(capsys.readouterr().out)
    assert "VIOLATION" in context
    assert "so" in context.lower()


def test_emit_dedupes_identical_context(cursor_post_write, capsys) -> None:
    """A second identical Post emit in the same session prints nothing."""
    cursor_post_write.emit("same finding", session_id="conv-1")
    first = capsys.readouterr().out
    assert _cursor_context(first) == "same finding"
    cursor_post_write.emit("same finding", session_id="conv-1")
    assert capsys.readouterr().out == ""


def test_claim_emit_slot_is_exclusive(
    cursor_post_write, tmp_path: Path
) -> None:
    """Only the first O_EXCL claim wins when two Post fires race."""
    slot = tmp_path / "emit__race"
    assert cursor_post_write.claim_emit_slot(slot) is True
    assert cursor_post_write.claim_emit_slot(slot) is False


def test_stop_output_followup_on_em_dash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor stop follow-up fires when last assistant text has an em dash."""
    stop = _load(
        "cursor_stop_output_scan",
        "hooks/adapters/cursor/stop_output_scan.py",
    )
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "role": "assistant",
                "message": {"content": "Done — merged."},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "status": "completed",
                    "loop_count": 0,
                    "transcript_path": str(transcript),
                }
            )
        ),
    )
    stop.main()
    out = json.loads(capsys.readouterr().out)
    assert "followup_message" in out
    assert (
        "em dash" in out["followup_message"].lower()
        or "—" in out["followup_message"]
    )


def test_stop_output_silent_when_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Cursor stop remains quiet when the last assistant text is clean."""
    stop = _load(
        "cursor_stop_output_scan_clean",
        "hooks/adapters/cursor/stop_output_scan.py",
    )
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "role": "assistant",
                "message": {"content": "Done. Merged the change."},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "status": "completed",
                    "loop_count": 0,
                    "transcript_path": str(transcript),
                }
            )
        ),
    )
    stop.main()
    assert capsys.readouterr().out.strip() in ("", "{}")
