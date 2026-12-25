"""Tests split from tests/test_cursor_hooks.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from adapter_install.install import SPECS
from adapter_install.install import reconcile_all_specs
from adapter_install.install import validate_dest_rel
from cursor_support import gate_check


def test_normalize_maps_cursor_write_fields() -> None:
    """Cursor Write uses toolName, path, and contents."""
    mapped = gate_check.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "Write",
            "arguments": {
                "path": "/tmp/note.md",
                "contents": "# Title\n",
            },
        }
    )
    assert mapped["tool_name"] == "Write"
    assert mapped["session_id"] == "conv-1"
    assert mapped["tool_input"]["file_path"] == "/tmp/note.md"
    assert mapped["tool_input"]["content"] == "# Title\n"


def test_intercept_edit_write_denies_first_markdown_write_under_cursor_harness(
    cursor_argv, isolated_criteria: Path, capsys
) -> None:
    """The first markdown Write is denied and load text is returned."""
    payload = gate_check.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "Write",
            "arguments": {
                "path": str(isolated_criteria / "note.md"),
                "contents": "# Title\n",
            },
        }
    )
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, gate_check.load_scenarios())
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"
    assert "markdown L2 body" in out["agent_message"]


def test_intercept_edit_write_allows_retry_under_cursor_harness(
    cursor_argv, isolated_criteria: Path, capsys
) -> None:
    """A second markdown Write in the same session is allowed."""
    payload = gate_check.normalize_payload(
        {
            "conversation_id": "conv-1",
            "toolName": "StrReplace",
            "arguments": {
                "path": str(isolated_criteria / "note.md"),
                "old_string": "a",
                "new_string": "b",
            },
        }
    )
    scenarios = gate_check.load_scenarios()
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios)
    capsys.readouterr()
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    assert out == {"permission": "allow"}


def test_find_most_specific_scenario_prefers_specific_glob() -> None:
    """A literal path_glob wins over a broader *.md glob."""
    scenarios = [
        {"id": "broad-md", "path_glob": ["*.md", "*.mdx"]},
        {
            "id": "narrow",
            "path_glob": ["exact-target.md", "alt-target.md", "*NESTED*"],
        },
    ]
    assert (
        gate_check.find_most_specific_scenario(
            scenarios, "/repo/exact-target.md"
        )["id"]
        == "narrow"
    )
    alt = gate_check.find_most_specific_scenario(
        scenarios, "/repo/alt-target.md"
    )
    assert alt["id"] == "narrow"
    nested = gate_check.find_most_specific_scenario(
        scenarios, "/repo/prefix_NESTED_suffix.md"
    )
    assert nested["id"] == "narrow"
    other = gate_check.find_most_specific_scenario(scenarios, "/repo/other.md")
    assert other["id"] == "broad-md"


def test_find_most_specific_scenario_prefers_tdd_glob_over_broad_python() -> (
    None
):
    """A TDD-style path_glob wins over a broader *.py glob."""
    scenarios = [
        {"id": "broad-py", "path_glob": ["*.py"]},
        {
            "id": "tdd",
            "path_glob": [
                "**/tests/**",
                "*_test.py",
                "*_test.go",
                "*.test.ts",
                "*.test.tsx",
                "*.spec.ts",
                "*.spec.tsx",
            ],
        },
    ]
    assert (
        gate_check.find_most_specific_scenario(
            scenarios, "/repo/module_test.py"
        )["id"]
        == "tdd"
    )
    assert (
        gate_check.find_most_specific_scenario(scenarios, "/repo/module.py")[
            "id"
        ]
        == "broad-py"
    )
    assert (
        gate_check.find_most_specific_scenario(
            scenarios, "/repo/widget.test.ts"
        )["id"]
        == "tdd"
    )


@pytest.mark.parametrize(
    "filename",
    [
        "exact-target.md",
        "alt-target.md",
        "prefix_NESTED_suffix.md",
    ],
)
def test_cursor_intercept_edit_write_narrow_scenario_denies_and_injects_context(
    cursor_argv,
    cursor_specificity_criteria: Path,
    filename: str,
    capsys,
) -> None:
    """Narrow path_glob match denies with scenario load on first write."""
    target = cursor_specificity_criteria / filename
    payload = gate_check.normalize_payload(
        {
            "conversation_id": f"conv-narrow-{filename}",
            "toolName": "Write",
            "arguments": {
                "path": str(target),
                "contents": "# title\n",
            },
        }
    )
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, gate_check.load_scenarios())
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"
    assert "NARROW_LOAD_A_MARKER" in out["agent_message"]
    assert "NARROW_LOAD_B_MARKER" in out["agent_message"]


def test_cursor_intercept_edit_write_broad_scenario_injects_broad_context_only(
    cursor_argv, cursor_specificity_criteria: Path, capsys
) -> None:
    """A path matched only by *.md gets the broad scenario load."""
    scenarios = gate_check.load_scenarios()
    meta = gate_check.find_most_specific_scenario(scenarios, "/repo/other.md")
    assert meta["id"] == "broad-md"
    target = cursor_specificity_criteria / "other.md"
    payload = gate_check.normalize_payload(
        {
            "conversation_id": "conv-broad",
            "toolName": "Write",
            "arguments": {
                "path": str(target),
                "contents": "# title\n",
            },
        }
    )
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"
    assert "BROAD_LOAD_MARKER" in out["agent_message"]
    assert "NARROW_LOAD_A_MARKER" not in out["agent_message"]


def test_apply_materializes_cursor_gate_files(tmp_path: Path) -> None:
    """Apply copies Cursor hook scripts and hooks.json under home."""
    home = tmp_path / "home"
    home.mkdir()
    root = Path(__file__).resolve().parents[3]
    assert reconcile_all_specs(root, home) == 0
    hooks = home / ".cursor" / "hooks"
    gate = hooks / "gate-check.py"
    post = hooks / "post-write-review.py"
    stop = hooks / "stop-output-scan.py"
    skill = hooks / "skill-module-gate.py"
    config = home / ".cursor" / "hooks.json"
    assert (
        gate.read_bytes()
        == (
            root / "hooks" / "adapters" / "claude" / "gate-check.py"
        ).read_bytes()
    )
    assert (
        post.read_bytes()
        == (
            root / "hooks" / "adapters" / "claude" / "post-write-review.py"
        ).read_bytes()
    )
    assert (
        stop.read_bytes()
        == (
            root / "hooks" / "adapters" / "cursor" / "stop-output-scan.py"
        ).read_bytes()
    )
    assert (
        skill.read_bytes()
        == (
            root / "hooks" / "adapters" / "cursor" / "skill-module-gate.py"
        ).read_bytes()
    )
    config_text = config.read_text(encoding="utf-8")
    assert '"failClosed": true' in config_text
    assert '"postToolUse"' in config_text
    assert '"stop"' in config_text
    assert "post-write-review.py" in config_text
    assert "stop-output-scan.py" in config_text
    assert "skill-module-gate.py" in config_text
    assert not (home / ".cursor" / "settings.json").exists()


def test_cursor_hooks_json_is_allow_listed() -> None:
    """hooks.json is an installer dest. settings.json remains rejected."""
    validate_dest_rel(".cursor/hooks.json")
    validate_dest_rel(".cursor/hooks/gate-check.py")
    validate_dest_rel(".cursor/hooks/post-write-review.py")
    validate_dest_rel(".cursor/hooks/stop-output-scan.py")
    validate_dest_rel(".cursor/hooks/skill-module-gate.py")
    with pytest.raises(ValueError, match="dest not in allow-list"):
        validate_dest_rel(".cursor/settings.json")
    dests = {spec.dest for spec in SPECS}
    assert ".cursor/hooks.json" in dests
    assert ".cursor/hooks/gate-check.py" in dests
    assert ".cursor/hooks/post-write-review.py" in dests
    assert ".cursor/hooks/stop-output-scan.py" in dests
    assert ".cursor/hooks/skill-module-gate.py" in dests


def test_cursor_hooks_json_source_wires_pre_post_stop() -> None:
    """Repo hooks.json registers Pre, Post, Stop, and skill-module gate."""
    root = Path(__file__).resolve().parents[3]
    config = json.loads(
        (root / "hooks" / "adapters" / "cursor" / "hooks.json").read_text(
            encoding="utf-8"
        )
    )
    hooks = config["hooks"]
    assert hooks["preToolUse"][0]["failClosed"] is True
    assert "gate-check.py" in hooks["preToolUse"][0]["command"]
    assert any(
        "skill-module-gate.py" in entry["command"]
        for entry in hooks["preToolUse"]
    )
    assert hooks["postToolUse"][0]["failClosed"] is True
    assert "post-write-review.py" in hooks["postToolUse"][0]["command"]
    assert "stop-output-scan.py" in hooks["stop"][0]["command"]


def test_is_cursor_harness_ignores_relative_argv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """User-hook argv `hooks/gate-check.py` still selects Cursor JSON."""
    monkeypatch.setattr(sys, "argv", ["hooks/gate-check.py"])
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.cursor/hooks/gate-check.py"
    )
    assert gate_check.is_cursor_harness() is True
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.claude/hooks/gate-check.py"
    )
    assert gate_check.is_cursor_harness() is False
