"""Tests for the Cursor copy of Claude gate-check and post-write-review."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest


def _load(name: str, rel_path: str):
    root = Path(__file__).resolve().parents[3]
    path = root / rel_path
    parent = str(path.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate_check = _load("cursor_gate_check", "hooks/adapters/claude/gate_check.py")

post_write_review = _load(
    "cursor_post_write_review",
    "hooks/adapters/claude/post_write_review.py",
)


@pytest.fixture
def cursor_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cursor protocol is selected from the materialized hooks path."""
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.cursor/hooks/gate-check.py"
    )


@pytest.fixture
def isolated_criteria(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """CRITERIA_DIR and STATE_DIR default to a live uid path under /tmp."""
    criteria = tmp_path / "criteria"
    references = criteria / "references"
    references.mkdir(parents=True)
    (criteria / "markdown.md").write_text(
        (
            "---\n"
            "id: markdown\n"
            "observables:\n"
            '    path_glob: ["*.md"]\n'
            "load:\n"
            "    - references/lang-md.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (references / "lang-md.md").write_text(
        "markdown L2 body\n", encoding="utf-8"
    )
    monkeypatch.setattr(gate_check, "CRITERIA_DIR", criteria)
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    return tmp_path


NARROW_PATH_GLOB = (
    '    path_glob: ["exact-target.md", "alt-target.md", "*NESTED*"]\n'
)


@pytest.fixture
def cursor_specificity_criteria(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Isolated criteria: one narrow path_glob and one broad *.md glob."""
    criteria = tmp_path / "criteria"
    references = criteria / "references"
    references.mkdir(parents=True)
    (criteria / "broad-md.md").write_text(
        (
            "---\n"
            "id: broad-md\n"
            "observables:\n"
            '    path_glob: ["*.md", "*.mdx"]\n'
            "load:\n"
            "    - references/broad-load.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (criteria / "narrow.md").write_text(
        (
            "---\n"
            "id: narrow\n"
            "observables:\n"
            f"{NARROW_PATH_GLOB}"
            "load:\n"
            "    - references/narrow-load-a.md\n"
            "    - references/narrow-load-b.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (references / "broad-load.md").write_text(
        "BROAD_LOAD_MARKER\n",
        encoding="utf-8",
    )
    (references / "narrow-load-a.md").write_text(
        "NARROW_LOAD_A_MARKER\n",
        encoding="utf-8",
    )
    (references / "narrow-load-b.md").write_text(
        "NARROW_LOAD_B_MARKER\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(gate_check, "CRITERIA_DIR", criteria)
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    return tmp_path


@pytest.fixture
def cursor_post_write(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Materialized Cursor post-write-review path and isolated state dirs."""
    monkeypatch.setattr(
        post_write_review,
        "__file__",
        "/tmp/home/.cursor/hooks/post-write-review.py",
    )
    monkeypatch.setattr(post_write_review, "STATE_DIR", tmp_path / "post-state")
    criteria = tmp_path / "criteria"
    criteria.mkdir()
    monkeypatch.setattr(post_write_review, "CRITERIA_DIR", criteria)
    return post_write_review


def _cursor_context(stdout: str) -> str:
    """Cursor postToolUse must emit flat additional_context only."""
    body = json.loads(stdout)
    assert "hookSpecificOutput" not in body
    assert "additional_context" in body
    return body["additional_context"]


def _assert_cursor_external_write_denied(out: dict) -> None:
    """Cursor denies without ask and without an AskUserQuestion instruction."""
    assert out["permission"] == "deny"
    combined = out.get("user_message", "") + out.get("agent_message", "")
    assert "Call AskUserQuestion" not in combined
    assert "external write L2" not in out.get("agent_message", "")
    assert "Do not invoke AskQuestion" in out.get("user_message", "")


def _external_write_scenarios(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Install a minimal external-write scenario under CRITERIA_DIR."""
    criteria = tmp_path / "criteria"
    criteria.mkdir(parents=True, exist_ok=True)
    (criteria / "external-write.md").write_text(
        (
            "---\n"
            "id: external-write\n"
            "observables:\n"
            '    command_prefix: ["git ", "glab ", "gh "]\n'
            '    command_glob: ["glab api --method"]\n'
            '    readonly_command_glob: ["git status", "glab api projects"]\n'
            "load:\n"
            "    - references/"
            "301_Default_State_and_Authorization_Boundaries.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    references = criteria / "references"
    references.mkdir(parents=True, exist_ok=True)
    (
        references / "301_Default_State_and_Authorization_Boundaries.md"
    ).write_text("external write L2\n", encoding="utf-8")
    monkeypatch.setattr(gate_check, "CRITERIA_DIR", criteria)
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    return gate_check.load_scenarios()


def _phrase_transcript(tmp_path: Path, phrase: str) -> Path:
    """Claude JSONL turn whose AskUserQuestion tool_result content is phrase."""
    path = tmp_path / f"transcript-{phrase}.jsonl"
    ask_event = {
        "type": "assistant",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "id": "tu_ask",
                    "name": "AskUserQuestion",
                }
            ]
        },
    }
    event = {
        "type": "user",
        "message": {
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "tu_ask",
                    "content": phrase,
                }
            ]
        },
    }
    path.write_text(
        json.dumps(ask_event) + "\n" + json.dumps(event) + "\n",
        encoding="utf-8",
    )
    return path


def _approve_transcript(tmp_path: Path) -> Path:
    """Claude JSONL turn whose tool_result label is Approve."""
    return _phrase_transcript(tmp_path, "Approve")
