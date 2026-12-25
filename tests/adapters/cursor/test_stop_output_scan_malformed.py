"""Regression tests for malformed JSON inputs in Cursor stop_output_scan."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from cursor_support import _load


def test_load_last_assistant_text_skips_non_dict_json_lines(
    tmp_path: Path,
) -> None:
    """Valid non-dict JSON transcript lines must be skipped safely."""
    stop = _load(
        "cursor_stop_output_scan_nondict_line",
        "hooks/adapters/cursor/stop_output_scan.py",
    )
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        'null\n[]\n42\n{"role": "assistant", "message": {"content": "ok"}}\n',
        encoding="utf-8",
    )
    assert stop.load_last_assistant_text(str(transcript)) == "ok"


@pytest.mark.parametrize("raw_stdin", ["null", "[]", "42"])
def test_stop_output_scan_main_handles_non_dict_stdin(
    raw_stdin: str, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """Non-dict JSON payloads on stdin must emit empty JSON object."""
    stop = _load(
        "cursor_stop_output_scan_nondict_stdin",
        "hooks/adapters/cursor/stop_output_scan.py",
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(raw_stdin))
    stop.main()
    assert capsys.readouterr().out.strip() == "{}"
