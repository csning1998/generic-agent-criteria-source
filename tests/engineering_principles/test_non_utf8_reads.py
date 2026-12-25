"""Regression tests for non-UTF-8 file reads in payload and tdd tokens."""

from __future__ import annotations

from pathlib import Path

from engineering_principles.runtime.payload import _load_file_within_limit
from engineering_principles.tdd.tokens import _load_file_text


def test_load_file_within_limit_returns_empty_on_non_utf8(
    tmp_path: Path,
) -> None:
    """Binary or legacy-encoded files must return empty string cleanly."""
    bad = tmp_path / "binary.bin"
    bad.write_bytes(b"\xff\xfe\x00\x01")
    assert _load_file_within_limit(str(bad)) == ""


def test_load_file_text_returns_empty_on_non_utf8(tmp_path: Path) -> None:
    """Binary or legacy-encoded files must return empty string cleanly."""
    bad = tmp_path / "legacy.py"
    bad.write_bytes(b"\xff\xfe\x00\x01")
    assert _load_file_text(str(bad)) == ""
