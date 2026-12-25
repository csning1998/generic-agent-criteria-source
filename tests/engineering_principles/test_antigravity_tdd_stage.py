"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from agy_support import _agy_payload
from agy_support import _write_transcript
from engineering_principles.dispatch import intercept_post_tool_use
from engineering_principles.dispatch import intercept_stop
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd.paths import is_git_dirty_path
from engineering_principles.tdd.state_machine import record_tdd_post_tool


def test_intercept_post_tool_use_transcript_nonzero_exit_marks_red_verified(
    agy_workspace: Path,
    tmp_path: Path,
) -> None:
    """Detect failing run_command exit code from transcript without error."""
    test_file = agy_workspace / "tests" / "test_sample.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("def test_x():\n    assert False\n", encoding="utf-8")

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "step_index": 5,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [
                    {
                        "name": "run_command",
                        "args": {"CommandLine": "uv run pytest -q"},
                    }
                ],
            }
        )
        + "\n"
        + json.dumps(
            {
                "step_index": 6,
                "type": "GENERIC",
                "status": "DONE",
                "content": (
                    "Command exited with code 1.\n\nCommand output:\n1 failed\n"
                ),
            }
        )
        + "\n",
        encoding="utf-8",
    )

    edit_post = _agy_payload(
        "edit_file",
        {"Path": str(test_file)},
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    intercept_post_tool_use(edit_post)

    cmd_post = _agy_payload(
        "run_command",
        {"CommandLine": "uv run pytest -q"},
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    cmd_post["stepIdx"] = 5
    intercept_post_tool_use(cmd_post)

    updated = load_state(cmd_post)
    assert updated["tdd_stage"] == "red_verified"


def test_intercept_post_tool_use_transcript_nonzero_exit_keeps_green_unpassed(
    agy_workspace: Path,
    tmp_path: Path,
) -> None:
    """Do not mark green tests passed when transcript shows non-zero exit."""
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "step_index": 8,
                "type": "GENERIC",
                "status": "DONE",
                "content": (
                    "Command exited with code 1.\n\n"
                    "Command output:\n1 failed, 2 passed\n"
                ),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    payload = _agy_payload(
        "run_command",
        {"CommandLine": "uv run pytest -q"},
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    payload["stepIdx"] = 7
    state = load_state(payload)
    state["tdd_stage"] = "green_authorized"
    state["tdd_prod_mutated_in_green"] = True
    persist_state(payload, state)

    intercept_post_tool_use(payload)
    updated = load_state(payload)
    assert updated["tdd_tests_passed_in_green"] is False
    assert updated["tdd_stage"] == "green_authorized"


def test_record_tdd_post_tool_composite_and_chained_commands_track_components(
    agy_workspace: Path,
    tmp_path: Path,
) -> None:
    """Verify wrapper script lint flag and chained ruff failure isolation."""
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "step_index": 4,
                "type": "GENERIC",
                "status": "DONE",
                "content": (
                    "Command exited with code 1.\n\n"
                    "Command output:\nE501 Line too long (84 > 80)\n"
                ),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    payload = _agy_payload(
        "run_command",
        {"CommandLine": "uv run ruff check . && uv run pytest -q"},
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    payload["stepIdx"] = 3
    state = load_state(payload)
    state["tdd_stage"] = "red_pending_verification"
    persist_state(payload, state)

    intercept_post_tool_use(payload)
    after_ruff_err = load_state(payload)
    assert after_ruff_err["tdd_stage"] == "red_pending_verification"
    assert after_ruff_err["tdd_lint_verified"] is False

    state["tdd_stage"] = "green_authorized"
    state["tdd_prod_mutated_in_green"] = True
    state["tdd_lint_verified"] = False
    state["tdd_tests_passed_in_green"] = False
    persist_state(payload, state)

    record_tdd_post_tool(payload, "runcommand", "", "./pytest.sh")
    after_wrapper = load_state(payload)
    assert after_wrapper["tdd_lint_verified"] is True
    assert after_wrapper["tdd_stage"] == "idle"


def test_intercept_stop_user_canceled_allows_termination_without_continue(
    agy_workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Allow immediate stop when terminationReason is USER_CANCELED."""
    payload = _agy_payload("", {}, workspace_paths=[str(agy_workspace)])
    state = load_state(payload)
    state["tdd_stage"] = "red_pending_verification"
    persist_state(payload, state)

    stop_payload = {
        **_agy_payload("", {}, workspace_paths=[str(agy_workspace)]),
        "hookEventName": "Stop",
        "terminationReason": "USER_CANCELED",
    }
    code = intercept_stop(stop_payload)
    assert code == 0
    assert capsys.readouterr().out.strip() == ""


def test_intercept_stop_continuation_repeat_reason_breaks_loop(
    agy_workspace: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Allow stop when same block reason repeats under continuationActive."""
    from engineering_principles.dispatch import dispatch

    transcript = tmp_path / "transcript.jsonl"
    _write_transcript(transcript, ["Fix failing test"])

    base = _agy_payload(
        "",
        {},
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    state = load_state(base)
    state["tdd_stage"] = "red_pending_verification"
    persist_state(base, state)

    first = {
        **base,
        "hookEventName": "Stop",
        "terminationReason": "NO_TOOL_CALL",
        "continuationActive": False,
    }
    assert intercept_stop(first) == 0
    first_out = json.loads(capsys.readouterr().out)
    assert first_out.get("decision") == "continue"

    second = {
        **base,
        "hookEventName": "Stop",
        "terminationReason": "NO_TOOL_CALL",
        "continuationActive": True,
    }
    assert intercept_stop(second) == 0
    assert capsys.readouterr().out.strip() == ""

    _write_transcript(transcript, ["Fix failing test", "Run again"])
    dispatch(
        {
            **base,
            "hookEventName": "PreInvocation",
            "lastUserInput": "<USER_REQUEST>\nRun again\n</USER_REQUEST>",
        }
    )
    third = {
        **base,
        "hookEventName": "Stop",
        "terminationReason": "NO_TOOL_CALL",
        "continuationActive": False,
    }
    assert intercept_stop(third) == 0
    third_out = json.loads(capsys.readouterr().out)
    assert third_out.get("decision") == "continue"


def test_is_git_dirty_path_nested_repo_clean_file_returns_false(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve nested git root cleanly when parent workspace is non-git."""
    parent_ws = tmp_path / "parent_ws"
    repo = parent_ws / "sub" / "repo"
    test_file = repo / "tests" / "test_demo.py"
    test_file.parent.mkdir(parents=True)
    (repo / ".git").mkdir()
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    captured: dict[str, object] = {}

    def fake_run(
        cmd: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        captured["cmd"] = cmd
        captured["cwd"] = kwargs.get("cwd")
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="", stderr=""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert is_git_dirty_path(str(test_file), parent_ws) is False
    assert captured["cwd"] == repo
    assert captured["cmd"] == [
        "git",
        "status",
        "--porcelain",
        "--",
        str(test_file),
    ]
