"""Tests for the Claude Code gate-check and post-write-review hooks.

Loaded from their hyphenated filenames via importlib, since neither is a
valid Python module identifier for a plain `import` statement.
"""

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


gate_check = _load("gate_check", "hooks/adapters/claude/gate_check.py")

post_write_review = _load(
    "post_write_review", "hooks/adapters/claude/post_write_review.py"
)


@pytest.fixture(autouse=True)
def _isolated_state_dirs(tmp_path, monkeypatch):
    """Redirect both hooks' state and criteria dirs under tmp_path.

    Both modules default STATE_DIR to a fixed, uid-namespaced /tmp path
    shared with this developer's live Claude Code session; running the
    hooks unmodified here would pollute or read that real session state.
    """
    criteria_dir = tmp_path / "criteria"
    criteria_dir.mkdir()
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    monkeypatch.setattr(gate_check, "CRITERIA_DIR", criteria_dir)
    monkeypatch.setattr(post_write_review, "STATE_DIR", tmp_path / "post-state")
    monkeypatch.setattr(post_write_review, "CRITERIA_DIR", criteria_dir)


def _run_intercept_edit_write(payload, capsys):
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios=[])
    return json.loads(capsys.readouterr().out)


HOOK_SCRIPT_WITH_BIND_MOUNT = (
    "#!/bin/sh\n"
    'podman run --rm -v "${REPO_ROOT}/.git:/repo/.git:ro" -w /repo \\\n'
    "    docker.io/zricethezav/gitleaks:v8.30.1 protect --staged\n"
)

NARROW_PATH_GLOB = (
    '    path_glob: ["exact-target.md", "alt-target.md", "*NESTED*"]\n'
)


@pytest.fixture
def specificity_gate_criteria(tmp_path: Path) -> Path:
    """Isolated criteria: one narrow path_glob and one broad *.md glob."""
    criteria = gate_check.CRITERIA_DIR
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
    (references / "broad-load.md").write_text("BROAD_LOAD_MARKER\n")
    (references / "narrow-load-a.md").write_text("NARROW_LOAD_A_MARKER\n")
    (references / "narrow-load-b.md").write_text("NARROW_LOAD_B_MARKER\n")
    return tmp_path


def _run_enforce_injection(session_id, meta, capsys):
    with pytest.raises(SystemExit):
        gate_check.enforce_scenario_context_injection(session_id, meta)
    return json.loads(capsys.readouterr().out)


def _write_transcript(tmp_path, content: str) -> str:
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"type": "user", "message": {"content": content}}) + "\n"
    )
    return str(transcript)


def _run_intercept_bash(payload, scenarios, capsys):
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios=scenarios)
    return json.loads(capsys.readouterr().out)


EXTERNAL_WRITE_META = {
    "id": "external-write",
    "command_prefix": ["git "],
    "command_glob": ["git push", "git commit"],
    "readonly_command_glob": ["git status", "git log"],
}


def _run_main_and_capture(payload, monkeypatch) -> str:
    import contextlib
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        post_write_review.main()
    return buf.getvalue()


def _edit_payload(target, new_string: str) -> dict:
    return {
        "tool_name": "Edit",
        "session_id": "s1",
        "tool_input": {
            "file_path": str(target),
            "old_string": "x",
            "new_string": new_string,
        },
    }
