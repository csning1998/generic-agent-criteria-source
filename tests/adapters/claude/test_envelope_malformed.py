"""Regression tests for malformed transcript blocks in Claude envelope."""

from __future__ import annotations

from claude_support import gate_check


def test_extract_latest_user_prompt_ignores_non_string_text_block() -> None:
    """Non-string text fields in content blocks must not raise TypeError."""
    events = [
        {
            "type": "user",
            "message": {
                "content": [
                    {"type": "text", "text": None},
                    {"type": "text", "text": "hello"},
                ]
            },
        }
    ]
    assert gate_check.extract_latest_user_prompt(events) == "hello"


def test_extract_latest_user_prompt_ignores_null_message() -> None:
    """User events with null or non-dict message must not raise."""
    events = [
        {"type": "user", "message": None},
        {"type": "user", "message": "not-a-dict"},
        {"type": "user", "message": {"content": "clean"}},
    ]
    assert gate_check.extract_latest_user_prompt(events) == "clean"
