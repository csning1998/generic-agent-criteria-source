"""Shared fixtures for Cursor adapter tests."""

from __future__ import annotations

from cursor_support import cursor_argv
from cursor_support import cursor_post_write
from cursor_support import cursor_specificity_criteria
from cursor_support import isolated_criteria


__all__ = [
    "cursor_argv",
    "cursor_post_write",
    "cursor_specificity_criteria",
    "isolated_criteria",
]
