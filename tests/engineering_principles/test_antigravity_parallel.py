"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from agy_support import _agy_payload
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.auth import record_tdd_prompt_authorization


@pytest.mark.parametrize(
    ("phrase", "want_authorized"),
    [
        ("進入 Green 步驟", True),
        ("進入 green 階段", True),
        ("授權轉綠", True),
        ("不要進入 Green 步驟", False),
        ("現在可以進入 Green 步驟嗎？", False),
    ],
)
def test_record_tdd_prompt_authorization_bilingual_green_phrases(
    agy_workspace: Path,
    phrase: str,
    want_authorized: bool,
) -> None:
    """Accept affirmative bilingual green authorization and ignore negations."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    persist_state(payload, state)

    result = record_tdd_prompt_authorization(payload, phrase)
    assert result is want_authorized
    expected_stage = "green_authorized" if want_authorized else "red_verified"
    assert load_state(payload)["tdd_stage"] == expected_stage


def test_load_state_migrates_legacy_premature_green_to_idle(
    agy_workspace: Path,
) -> None:
    """Legacy state files wedged in premature_green migrate cleanly to idle."""
    from engineering_principles.runtime.state import resolve_state_path

    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state_path = resolve_state_path(payload)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "version": 2,
                "tdd_stage": "premature_green",
                "tdd_modified_tests": ["pkg/a_test.go"],
            }
        ),
        encoding="utf-8",
    )

    loaded = load_state(payload)
    assert loaded["tdd_stage"] == "idle"
    assert loaded["tdd_modified_tests"] == []
