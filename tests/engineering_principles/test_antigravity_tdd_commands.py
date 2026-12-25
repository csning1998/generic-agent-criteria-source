"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from agy_support import _agy_payload
from agy_support import _run_pre_tool_use
from agy_support import _write_transcript
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.auth import record_tdd_prompt_authorization
from engineering_principles.tdd.state_machine import find_tdd_write_deny_reason
from engineering_principles.tdd.state_machine import record_tdd_post_tool


@pytest.mark.parametrize(
    ("questions_arg", "expected_decision"),
    [
        (
            [
                {
                    "question": "是否授權進入綠燈階段？",
                    "options": ["授權轉綠（可以轉綠）", "維持紅燈"],
                }
            ],
            "deny",
        ),
        (
            [
                {
                    "question": "請確認設定檔案路徑為 dev 還是 staging？",
                    "options": ["dev", "staging"],
                }
            ],
            "allow",
        ),
    ],
)
def test_intercept_pre_tool_use_ask_question_green_solicitation_denies(
    agy_workspace: Path,
    questions_arg: list[dict],
    expected_decision: str,
) -> None:
    """Deny ask_question soliciting green authorization in non-idle TDD."""
    payload = _agy_payload(
        "ask_question",
        {"questions": questions_arg},
        workspace_paths=[str(agy_workspace)],
    )
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    persist_state(payload, state)

    _code, res = _run_pre_tool_use(payload)
    assert res.get("decision") == expected_decision
    if expected_decision == "deny":
        assert "202" in res.get("reason", "")


@pytest.mark.parametrize(
    "prompt",
    [
        "對話框跳出的 prompt 不能取代「可以轉綠」的代理輸出",
        "不要轉綠",
        "現在可以轉綠嗎？",
        "do not proceed to green",
    ],
)
def test_record_tdd_prompt_authorization_non_affirmative_ignores_transition(
    agy_workspace: Path,
    tmp_path: Path,
    prompt: str,
) -> None:
    """Ignore negated, quoted, or interrogative mentions of green phrases."""
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, [prompt])
    payload = _agy_payload(
        "",
        {},
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    persist_state(payload, state)

    record_tdd_prompt_authorization(payload, prompt)
    assert load_state(payload)["tdd_stage"] == "red_verified"

    prod_file = agy_workspace / "service.py"
    prod_file.write_text("# prod\n", encoding="utf-8")
    deny_reason = find_tdd_write_deny_reason(
        payload, str(prod_file), "def run():\n    return 1\n"
    )
    assert deny_reason is not None


def test_find_tdd_write_deny_reason_consumed_auth_key_denies_second_cycle(
    agy_workspace: Path,
    tmp_path: Path,
) -> None:
    """Consumed green authorization must not auto-authorize a subsequent red."""
    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, ["可以轉綠"])
    prod_file = agy_workspace / "service.py"
    prod_file.write_text("# prod\n", encoding="utf-8")
    test_file = agy_workspace / "tests" / "test_service.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(
        "def test_one():\n    assert False\n", encoding="utf-8"
    )

    payload = _agy_payload(
        "edit_file",
        {"Path": str(prod_file)},
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    state = load_state(payload)
    state["tdd_stage"] = "red_verified"
    persist_state(payload, state)

    assert (
        find_tdd_write_deny_reason(
            payload, str(prod_file), "def calc():\n    return 1\n"
        )
        is None
    )
    record_tdd_post_tool(payload, "editfile", str(prod_file), "")
    record_tdd_post_tool(payload, "runcommand", "", "pytest")
    record_tdd_post_tool(payload, "runcommand", "", "ruff check .")
    assert load_state(payload)["tdd_stage"] == "idle"

    record_tdd_post_tool(payload, "editfile", str(test_file), "")
    assert load_state(payload)["tdd_stage"] == "red_pending_verification"
    second_reason = find_tdd_write_deny_reason(
        payload, str(prod_file), "def calc2():\n    return 2\n"
    )
    assert second_reason is not None
    assert "202(a)(1)" in second_reason


def test_dispatch_pre_invocation_records_prompt_and_resets_stop_counter(
    agy_workspace: Path,
) -> None:
    """PreInvocation records last_prompt and clears prior stop_block_count."""
    from engineering_principles.dispatch import dispatch

    payload = {
        **_agy_payload("", {}, workspace_paths=[str(agy_workspace)]),
        "hookEventName": "PreInvocation",
        "lastUserInput": "<USER_REQUEST>\n請調整文件\n</USER_REQUEST>",
    }
    state = load_state(payload)
    state["stop_block_count"] = 2
    state["last_stop_block_reason"] = "prior reason"
    persist_state(payload, state)

    assert dispatch(payload) == 0
    updated = load_state(payload)
    assert updated["last_prompt"] == "請調整文件"
    assert updated["stop_block_count"] == 0


def test_load_command_outcome_handles_parallel_tool_calls_offset(
    tmp_path: Path,
) -> None:
    """Resolve GENERIC step beyond step_idx+1 when parallel calls occur."""
    from engineering_principles.runtime.payload import (
        load_command_execution_outcome,
    )

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "step_index": 10,
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "arguments": {"Path": "/tmp/a.py"},
                            },
                            {
                                "name": "run_command",
                                "arguments": {
                                    "CommandLine": "uv run pytest tests/x.py"
                                },
                            },
                        ],
                    }
                ),
                json.dumps(
                    {
                        "step_index": 11,
                        "type": "GENERIC",
                        "status": "DONE",
                        "content": "Shown lines 1-10",
                    }
                ),
                json.dumps(
                    {
                        "step_index": 12,
                        "type": "GENERIC",
                        "status": "DONE",
                        "content": "Command exited with code 1.\n1 failed",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    payload = {
        **_agy_payload(
            "run_command",
            {"CommandLine": "uv run pytest tests/x.py"},
            transcript_path=str(transcript),
        ),
        "stepIdx": 10,
    }
    has_error, output_text = load_command_execution_outcome(payload)
    assert has_error is True
    assert "Command exited with code 1." in output_text


def test_load_command_outcome_matches_specific_parallel_run_command(
    tmp_path: Path,
) -> None:
    """Match the specific parallel run_command instead of taking the last."""
    from engineering_principles.runtime.payload import (
        load_command_execution_outcome,
    )

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "step_index": 20,
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [
                            {
                                "name": "run_command",
                                "arguments": {
                                    "CommandLine": "uv run ruff check ."
                                },
                            },
                            {
                                "name": "run_command",
                                "arguments": {
                                    "CommandLine": "uv run pytest tests/x.py"
                                },
                            },
                        ],
                    }
                ),
                json.dumps(
                    {
                        "step_index": 21,
                        "type": "GENERIC",
                        "status": "DONE",
                        "content": (
                            "Command exited with code 0.\nAll checks passed!"
                        ),
                    }
                ),
                json.dumps(
                    {
                        "step_index": 22,
                        "type": "GENERIC",
                        "status": "DONE",
                        "content": "Command exited with code 1.\n1 failed",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    lint_payload = {
        **_agy_payload(
            "run_command",
            {"CommandLine": "uv run ruff check ."},
            transcript_path=str(transcript),
        ),
        "stepIdx": 20,
    }
    lint_err, lint_out = load_command_execution_outcome(lint_payload)
    assert lint_err is False
    assert "All checks passed!" in lint_out

    test_payload = {
        **_agy_payload(
            "run_command",
            {"CommandLine": "uv run pytest tests/x.py"},
            transcript_path=str(transcript),
        ),
        "stepIdx": 20,
    }
    test_err, test_out = load_command_execution_outcome(test_payload)
    assert test_err is True
    assert "1 failed" in test_out
