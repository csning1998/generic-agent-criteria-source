"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from agy_support import _agy_payload
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.state_machine import find_tdd_stop_block_reason


def test_pre_invocation_same_turn_preserves_stop_block_count(
    agy_workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Same-turn PreInvocation continuations must not wipe stop_block_count."""
    from engineering_principles.dispatch import dispatch

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "測"})
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("sys.argv", ["ep"])
    test_file = agy_workspace / "tests" / "test_loop.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("def test_x():\n    assert False\n", encoding="utf-8")

    pre_inv = {
        **_agy_payload("", {}, workspace_paths=[str(agy_workspace)]),
        "hookEventName": "PreInvocation",
        "transcriptPath": str(transcript),
        "lastUserInput": "測",
    }
    assert dispatch(pre_inv) == 0

    state = load_state(pre_inv)
    state["tdd_stage"] = "red_pending_verification"
    state["tdd_modified_tests"] = [str(test_file)]
    persist_state(pre_inv, state)

    stop_first = {
        **_agy_payload("", {}, workspace_paths=[str(agy_workspace)]),
        "hookEventName": "Stop",
        "transcriptPath": str(transcript),
        "terminationReason": "NO_TOOL_CALL",
        "continuationActive": False,
    }
    assert dispatch(stop_first) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "continue"
    assert load_state(pre_inv)["stop_block_count"] == 1

    # Antigravity fires PreInvocation again on the same turn before continuing.
    assert dispatch(pre_inv) == 0
    assert load_state(pre_inv)["stop_block_count"] == 1

    stop_second = {**stop_first, "continuationActive": True}
    assert dispatch(stop_second) == 0
    assert capsys.readouterr().out == ""

    transcript.write_text(
        transcript.read_text(encoding="utf-8")
        + json.dumps({"step_index": 5, "type": "USER_INPUT", "content": "新"})
        + "\n",
        encoding="utf-8",
    )
    pre_next = {**pre_inv, "lastUserInput": "新"}
    assert dispatch(pre_next) == 0
    assert load_state(pre_inv)["stop_block_count"] == 0


def test_load_command_outcome_reads_steps_output_when_transcript_unflushed(
    tmp_path: Path,
) -> None:
    """Fall back to .system_generated/steps/<idx>/output.txt before flush."""
    from engineering_principles.runtime.payload import (
        load_command_execution_outcome,
    )

    sys_gen = tmp_path / ".system_generated"
    logs_dir = sys_gen / "logs"
    step_dir = sys_gen / "steps" / "101"
    logs_dir.mkdir(parents=True)
    step_dir.mkdir(parents=True)
    transcript = logs_dir / "transcript.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "step_index": 100,
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {
                        "name": "run_command",
                        "arguments": {"CommandLine": "uv run pytest"},
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (step_dir / "output.txt").write_text(
        "Command exited with code 1.\n1 failed\n", encoding="utf-8"
    )
    payload = {
        **_agy_payload(
            "run_command",
            {"CommandLine": "uv run pytest"},
            transcript_path=str(transcript),
        ),
        "stepIdx": 100,
    }
    has_error, output_text = load_command_execution_outcome(payload)
    assert has_error is True
    assert "Command exited with code 1." in output_text


def test_stop_reconciles_late_flushed_transcript_command_failure(
    agy_workspace: Path, tmp_path: Path
) -> None:
    """Reconcile pending command failure once transcript flushes before Stop."""
    from engineering_principles.dispatch import dispatch

    logs_dir = tmp_path / "logs"
    logs_dir.mkdir(parents=True)
    transcript = logs_dir / "transcript.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "step_index": 200,
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {
                        "name": "run_command",
                        "arguments": {
                            "CommandLine": "uv run pytest tests/a.py"
                        },
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    test_file = agy_workspace / "tests" / "test_a.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("def test_a():\n    assert False\n", encoding="utf-8")

    post_tool = {
        **_agy_payload(
            "run_command",
            {"CommandLine": "uv run pytest tests/a.py"},
            workspace_paths=[str(agy_workspace)],
            transcript_path=str(transcript),
        ),
        "hookEventName": "PostToolUse",
        "stepIdx": 200,
    }
    state = load_state(post_tool)
    state["tdd_stage"] = "red_pending_verification"
    state["tdd_modified_tests"] = [str(test_file)]
    state["tdd_lint_verified"] = True
    persist_state(post_tool, state)

    # Step 201 not flushed yet during PostToolUse.
    assert dispatch(post_tool) == 0

    # Transcript receives step 201 before Stop runs.
    transcript.write_text(
        transcript.read_text(encoding="utf-8")
        + json.dumps(
            {
                "step_index": 201,
                "type": "GENERIC",
                "status": "DONE",
                "content": "Command exited with code 1.\n1 failed",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    stop_payload = {
        **_agy_payload(
            "",
            {},
            workspace_paths=[str(agy_workspace)],
            transcript_path=str(transcript),
        ),
        "hookEventName": "Stop",
        "terminationReason": "NO_TOOL_CALL",
    }
    assert find_tdd_stop_block_reason(stop_payload) is None
    assert load_state(stop_payload)["tdd_stage"] == "red_verified"


@pytest.mark.parametrize(
    ("command", "output_text", "pre_lint", "want_stage", "want_lint"),
    [
        (
            "uv run ruff format --check . && uv run pytest",
            "1 file would be reformatted\n",
            True,
            "red_pending_verification",
            False,
        ),
        (
            "uv run pytest && uv run ruff check .",
            "1 failed\n",
            False,
            "red_verified",
            False,
        ),
    ],
)
def test_pending_red_failure_reverts_optimistic_flags_of_unrun_component(
    command: str,
    output_text: str,
    pre_lint: bool,
    want_stage: str,
    want_lint: bool,
) -> None:
    """A late failure restores the flags the optimistic pass set unrun."""
    from engineering_principles.tdd.commands import (
        _record_pending_command_failure,
    )

    state = {"tdd_stage": "idle", "tdd_lint_verified": True}
    item = {
        "command": command,
        "pre_stage": "red_pending_verification",
        "pre_lint_verified": pre_lint,
    }
    _record_pending_command_failure(state, item, command, output_text)
    assert state["tdd_stage"] == want_stage
    assert state["tdd_lint_verified"] is want_lint


def test_pending_green_test_failure_keeps_later_lint_pass() -> None:
    """A late test failure in green leaves a later linter pass intact."""
    from engineering_principles.tdd.commands import (
        _record_pending_command_failure,
    )

    state = {
        "tdd_stage": "green_authorized",
        "tdd_prod_mutated_in_green": True,
        "tdd_tests_passed_in_green": True,
        "tdd_lint_verified": True,
    }
    item = {
        "command": "uv run pytest",
        "pre_stage": "green_authorized",
        "pre_tests_passed_in_green": False,
        "pre_lint_verified": False,
    }
    _record_pending_command_failure(state, item, "uv run pytest", "1 failed\n")
    assert state["tdd_tests_passed_in_green"] is False
    assert state["tdd_lint_verified"] is True


def test_record_tdd_command_ruff_format_failure_keeps_red_pending() -> None:
    """Format-check failure alone in chained cmd must not verify red tests."""
    from engineering_principles.tdd.commands import record_tdd_command

    state = {"tdd_stage": "red_pending_verification", "tdd_lint_verified": True}
    changed = record_tdd_command(
        state,
        "uv run ruff format --check . && uv run pytest",
        True,
        "red_pending_verification",
        output_text="1 file would be reformatted\n",
    )
    assert changed is True
    assert state["tdd_lint_verified"] is False
    assert state["tdd_stage"] == "red_pending_verification"
