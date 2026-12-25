"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

from pathlib import Path

import pytest
from agy_support import _agy_payload
from agy_support import _run_pre_tool_use
from agy_support import _write_transcript
from engineering_principles.dispatch import intercept_post_tool_use
from engineering_principles.runtime.config import MUTATING_TOOLS
from engineering_principles.runtime.config import READ_TOOLS
from engineering_principles.runtime.payload import extract_command
from engineering_principles.runtime.payload import extract_file_path
from engineering_principles.runtime.payload import extract_new_text
from engineering_principles.runtime.payload import extract_tool_input
from engineering_principles.runtime.payload import load_old_text
from engineering_principles.runtime.payload import normalize_tool
from engineering_principles.runtime.state import extract_session_id
from engineering_principles.runtime.state import resolve_workspace_root


def test_agy_tools_registered_in_config() -> None:
    """AGY tool names must be in MUTATING_TOOLS and READ_TOOLS."""
    assert {
        "writetofile",
        "replacefilecontent",
        "multireplacefilecontent",
        "runcommand",
    }.issubset(MUTATING_TOOLS)
    assert "viewfile" in READ_TOOLS


def test_agy_payload_adapter_write_to_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Extract Antigravity write_to_file arguments and session metadata."""
    monkeypatch.delenv("GROK_SESSION_ID", raising=False)
    monkeypatch.delenv("GROK_WORKSPACE_ROOT", raising=False)
    payload = _agy_payload(
        "write_to_file",
        {
            "TargetFile": "/workspace/main.py",
            "Overwrite": True,
            "CodeContent": "print('hello')\n",
        },
        conversation_id="conv-456",
        workspace_paths=["/workspace"],
    )
    assert normalize_tool(payload) == "writetofile"
    tool_input = extract_tool_input(payload)
    assert tool_input["TargetFile"] == "/workspace/main.py"
    assert extract_file_path(tool_input) == "/workspace/main.py"
    assert extract_new_text(tool_input) == "print('hello')\n"
    assert extract_session_id(payload) == "conv-456"
    assert resolve_workspace_root(payload) == Path("/workspace")


def test_agy_payload_adapter_replace_file_content() -> None:
    """Extract Antigravity replace_file_content target and replacement text."""
    payload = _agy_payload(
        "replace_file_content",
        {
            "TargetFile": "/workspace/lib.py",
            "TargetContent": "def old(): pass",
            "ReplacementContent": "def new(): pass",
            "StartLine": 10,
            "EndLine": 20,
        },
    )
    assert normalize_tool(payload) == "replacefilecontent"
    tool_input = extract_tool_input(payload)
    assert extract_file_path(tool_input) == "/workspace/lib.py"
    assert extract_new_text(tool_input) == "def new(): pass"
    assert load_old_text(tool_input, "/workspace/lib.py") == "def old(): pass"


def test_agy_payload_adapter_multi_replace_file_content() -> None:
    """Extract Antigravity multi_replace_file_content chunks."""
    payload = _agy_payload(
        "multi_replace_file_content",
        {
            "TargetFile": "/workspace/lib.py",
            "ReplacementChunks": [
                {
                    "TargetContent": "chunk1_old",
                    "ReplacementContent": "chunk1_new",
                    "StartLine": 1,
                    "EndLine": 3,
                },
                {
                    "TargetContent": "chunk2_old",
                    "ReplacementContent": "chunk2_new",
                    "StartLine": 10,
                    "EndLine": 12,
                },
            ],
        },
    )
    assert normalize_tool(payload) == "multireplacefilecontent"
    tool_input = extract_tool_input(payload)
    assert extract_file_path(tool_input) == "/workspace/lib.py"
    new_text = extract_new_text(tool_input)
    assert "chunk1_new" in new_text
    assert "chunk2_new" in new_text
    old_text = load_old_text(tool_input, "/workspace/lib.py")
    assert "chunk1_old" in old_text
    assert "chunk2_old" in old_text


def test_agy_payload_adapter_view_file() -> None:
    """Extract Antigravity view_file absolute path."""
    payload = _agy_payload(
        "view_file",
        {
            "AbsolutePath": "/workspace/docs/spec.md",
            "StartLine": 1,
            "EndLine": 50,
        },
    )
    assert normalize_tool(payload) == "viewfile"
    tool_input = extract_tool_input(payload)
    assert extract_file_path(tool_input) == "/workspace/docs/spec.md"


def test_agy_payload_adapter_run_command() -> None:
    """Extract Antigravity run_command command line string."""
    payload = _agy_payload(
        "run_command",
        {
            "CommandLine": "git diff --staged",
            "Cwd": "/workspace",
            "WaitMsBeforeAsync": 2000,
        },
    )
    assert normalize_tool(payload) == "runcommand"
    tool_input = extract_tool_input(payload)
    assert extract_command(tool_input) == "git diff --staged"


@pytest.mark.parametrize(
    (
        "scenario",
        "file_exists",
        "requests",
        "expected_decision",
        "expected_reason_clause",
    ),
    [
        (
            "existing_without_phrase_denies",
            True,
            ["Please update the file"],
            "deny",
            "201(d)",
        ),
        (
            "existing_with_phrase_in_current_turn_allows",
            True,
            ["I allow full overwrite on existing.txt"],
            "allow",
            None,
        ),
        (
            "existing_with_phrase_in_prior_turn_only_denies",
            True,
            [
                "turn 1: allow full overwrite",
                "turn 2: please overwrite it now",
            ],
            "deny",
            "201(d)",
        ),
        (
            "brand_new_path_allows",
            False,
            [],
            "allow",
            None,
        ),
    ],
)
def test_agy_write_to_file_overwrite_gate(
    agy_workspace: Path,
    tmp_path: Path,
    scenario: str,
    file_exists: bool,
    requests: list[str],
    expected_decision: str,
    expected_reason_clause: str | None,
) -> None:
    """Verify write_to_file overwrite gate policies (§ 201(d)/(e))."""
    file = agy_workspace / "target.txt"
    if file_exists:
        file.write_text("initial content\n", encoding="utf-8")
    transcript = tmp_path / "transcript.jsonl"
    if requests:
        _write_transcript(transcript, requests)
    payload = _agy_payload(
        "write_to_file",
        {
            "TargetFile": str(file),
            "Overwrite": True,
            "CodeContent": "new content\n",
        },
        workspace_paths=[str(agy_workspace)],
        transcript_path=str(transcript),
    )
    _code, res = _run_pre_tool_use(payload)
    assert res.get("decision") == expected_decision
    if expected_reason_clause:
        assert expected_reason_clause in res.get("reason", "")


@pytest.mark.parametrize(
    (
        "scenario",
        "read_mode",
        "external_drift",
        "expected_decision",
        "expected_reason_clause",
    ),
    [
        (
            "uninspected_denies",
            None,
            False,
            "deny",
            "201(c)",
        ),
        (
            "partial_read_denies",
            "partial",
            False,
            "deny",
            "201(c)",
        ),
        (
            "full_read_clean_allows",
            "full",
            False,
            "allow",
            None,
        ),
        (
            "full_read_with_external_drift_denies",
            "full",
            True,
            "deny",
            "201(c)",
        ),
    ],
)
def test_agy_replace_file_content_read_gate(
    agy_workspace: Path,
    scenario: str,
    read_mode: str | None,
    external_drift: bool,
    expected_decision: str,
    expected_reason_clause: str | None,
) -> None:
    """Verify replace_file_content read-before-write invariants (§ 201(c))."""
    file = agy_workspace / "file.txt"
    file.write_text("line 1\nline 2\nline 3\n", encoding="utf-8")
    if read_mode == "partial":
        view_payload = _agy_payload(
            "view_file",
            {"AbsolutePath": str(file), "StartLine": 1, "EndLine": 2},
            workspace_paths=[str(agy_workspace)],
        )
        intercept_post_tool_use(view_payload)
    elif read_mode == "full":
        view_payload = _agy_payload(
            "view_file",
            {"AbsolutePath": str(file)},
            workspace_paths=[str(agy_workspace)],
        )
        intercept_post_tool_use(view_payload)

    if external_drift:
        file.write_text("line 1 edited externally\n", encoding="utf-8")

    replace_payload = _agy_payload(
        "replace_file_content",
        {
            "TargetFile": str(file),
            "TargetContent": "line 1",
            "ReplacementContent": "new 1",
        },
        workspace_paths=[str(agy_workspace)],
    )
    _code, res = _run_pre_tool_use(replace_payload)
    assert res.get("decision") == expected_decision
    if expected_reason_clause:
        assert expected_reason_clause in res.get("reason", "")
