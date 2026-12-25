"""Tests split from tests/test_antigravity_hooks.py."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pytest
from agy_support import _agy_payload
from agy_support import _run_pre_tool_use
from engineering_principles.dispatch import intercept_post_tool_use
from engineering_principles.runtime.config import MUTATING_TOOLS
from engineering_principles.runtime.config import READ_TOOLS
from engineering_principles.runtime.payload import extract_file_path
from engineering_principles.runtime.payload import extract_new_text
from engineering_principles.runtime.payload import extract_prompt_text
from engineering_principles.runtime.payload import extract_tool_input
from engineering_principles.runtime.payload import load_old_text
from engineering_principles.runtime.payload import normalize_tool


def test_agy_allow_consecutive_replace_after_own_mutation(
    agy_workspace: Path,
) -> None:
    """Allow consecutive mutations when session successfully mutates."""
    file = agy_workspace / "file.txt"
    file.write_text("initial\n", encoding="utf-8")
    view_payload = _agy_payload(
        "view_file",
        {"AbsolutePath": str(file)},
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(view_payload)
    file.write_text("mutated once\n", encoding="utf-8")
    post_payload = _agy_payload(
        "replace_file_content",
        {
            "TargetFile": str(file),
            "TargetContent": "initial",
            "ReplacementContent": "mutated once",
        },
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(post_payload)
    second_payload = _agy_payload(
        "replace_file_content",
        {
            "TargetFile": str(file),
            "TargetContent": "mutated once",
            "ReplacementContent": "mutated twice",
        },
        workspace_paths=[str(agy_workspace)],
    )
    _code, res = _run_pre_tool_use(second_payload)
    assert res.get("decision") == "allow"


@pytest.mark.parametrize(
    ("scenario", "is_brain_dir"),
    [
        ("outside_workspace_exempt", False),
        ("artifact_directory_exempt", True),
    ],
)
def test_agy_boundary_exemptions(
    agy_workspace: Path,
    tmp_path: Path,
    scenario: str,
    is_brain_dir: bool,
) -> None:
    """Exempt artifactDirectoryPath and out-of-workspace paths."""
    if is_brain_dir:
        target_dir = tmp_path / "brain"
        target_dir.mkdir(parents=True, exist_ok=True)
        file = target_dir / "plan.md"
        file.write_text("plan\n", encoding="utf-8")
        payload = _agy_payload(
            "replace_file_content",
            {
                "TargetFile": str(file),
                "TargetContent": "plan",
                "ReplacementContent": "updated",
            },
            workspace_paths=[str(agy_workspace)],
        )
        payload["artifactDirectoryPath"] = str(target_dir)
    else:
        outside = tmp_path / "outside.txt"
        outside.write_text("outside\n", encoding="utf-8")
        payload = _agy_payload(
            "replace_file_content",
            {
                "TargetFile": str(outside),
                "TargetContent": "outside",
                "ReplacementContent": "changed",
            },
            workspace_paths=[str(agy_workspace)],
        )

    _code, res = _run_pre_tool_use(payload)
    assert res.get("decision") == "allow"


@pytest.mark.parametrize(
    ("tool_name", "tool_args"),
    [
        (
            "write_to_file",
            {
                "CodeContent": (
                    "TABLE = {'title_contains':"
                    " 'collection://12345678-1234-1234-1234-123456789abc'}\n"
                ),
                "Overwrite": True,
            },
        ),
        (
            "replace_file_content",
            {
                "TargetContent": "pass",
                "ReplacementContent": (
                    "TABLE = {'title_contains':"
                    " 'collection://12345678-1234-1234-1234-123456789abc'}\n"
                ),
            },
        ),
        (
            "multi_replace_file_content",
            {
                "ReplacementChunks": [
                    {
                        "TargetContent": "pass",
                        "ReplacementContent": (
                            "TABLE = {'title_contains':"
                            " 'collection://12345678-1234-1234-1234-123456789abc'}\n"
                        ),
                    }
                ],
            },
        ),
    ],
)
def test_agy_skill_module_stateless_denial(
    agy_workspace: Path,
    tool_name: str,
    tool_args: dict,
) -> None:
    """Deny stateful content when AGY tools write to skill modules."""
    skill_dir = agy_workspace / "skills" / "skill-module-test" / "scripts"
    skill_dir.mkdir(parents=True, exist_ok=True)
    target = skill_dir / "tool.py"
    target.write_text("pass\n", encoding="utf-8")

    view_payload = _agy_payload(
        "view_file",
        {"AbsolutePath": str(target)},
        workspace_paths=[str(agy_workspace)],
    )
    intercept_post_tool_use(view_payload)

    args = dict(tool_args)
    args["TargetFile"] = str(target)
    payload = _agy_payload(
        tool_name,
        args,
        workspace_paths=[str(agy_workspace)],
    )
    payload["prompt"] = "allow full overwrite"
    code, res = _run_pre_tool_use(payload)
    assert code == 0
    assert res.get("decision") == "deny"
    assert "a module MUST be stateless" in res.get("reason", "")


def test_main_pre_tool_use_exception_uses_resolved_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Main delegates exit code selection to _resolve_pre_tool_exit_code."""
    from engineering_principles.dispatch import main

    payload = _agy_payload(
        "write_to_file",
        {"TargetFile": "/workspace/main.py", "CodeContent": "boom"},
    )
    monkeypatch.setattr(
        "engineering_principles.dispatch.dispatch",
        lambda _p: (_ for _ in ()).throw(
            RuntimeError("simulated dispatch error")
        ),
    )
    monkeypatch.setenv("GROK_HOOK_EVENT", "PreToolUse")
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps(payload)))
    code = main()
    assert code == 0
    captured = capsys.readouterr()
    res = json.loads(captured.out)
    assert res.get("decision") == "deny"
    assert "hook error while evaluating a write" in res.get("reason", "")


def test_config_antigravity2_tools_registered_in_tool_sets() -> None:
    """AGY 2.0 tool names writefile, editfile in MUTATING, readfile in READ."""
    assert {"writefile", "editfile"}.issubset(MUTATING_TOOLS)
    assert "readfile" in READ_TOOLS


def test_normalize_tool_read_file_returns_readfile() -> None:
    """Normalize tool name read_file to readfile."""
    payload = _agy_payload("read_file", {"Path": "/workspace/README.md"})
    assert normalize_tool(payload) == "readfile"


def test_extract_file_path_read_file_returns_path_field() -> None:
    """Extract Path parameter from Antigravity 2.0 read_file tool input."""
    payload = _agy_payload("read_file", {"Path": "/workspace/README.md"})
    tool_input = extract_tool_input(payload)
    assert extract_file_path(tool_input) == "/workspace/README.md"


def test_extract_new_text_write_file_returns_content_field() -> None:
    """Extract Content parameter from Antigravity 2.0 write_file tool input."""
    payload = _agy_payload(
        "write_file", {"Path": "/workspace/main.py", "Content": "print(1)\n"}
    )
    tool_input = extract_tool_input(payload)
    assert extract_file_path(tool_input) == "/workspace/main.py"
    assert extract_new_text(tool_input) == "print(1)\n"


def test_extract_new_text_edit_file_returns_replacement_field() -> None:
    """Extract Replacement parameter from edit_file tool input."""
    payload = _agy_payload(
        "edit_file",
        {
            "Path": "/workspace/main.py",
            "Target": "old",
            "Replacement": "new",
        },
    )
    tool_input = extract_tool_input(payload)
    assert extract_file_path(tool_input) == "/workspace/main.py"
    assert extract_new_text(tool_input) == "new"
    assert load_old_text(tool_input, "/workspace/main.py") == "old"


@pytest.mark.parametrize(
    ("raw_input", "expected_extracted"),
    [
        ("<USER_REQUEST>\n請更新檔案\n</USER_REQUEST>", "請更新檔案"),
        (
            "<USER_REQUEST>\nPlease update the file\n</USER_REQUEST>",
            "Please update the file",
        ),
        (
            "plain English prompt without tags",
            "plain English prompt without tags",
        ),
    ],
)
def test_extract_prompt_text_last_user_input_returns_clean_request(
    raw_input: str, expected_extracted: str
) -> None:
    """Extract lastUserInput from payload and strip tags in any language."""
    payload = {"lastUserInput": raw_input}
    assert extract_prompt_text(payload) == expected_extracted
