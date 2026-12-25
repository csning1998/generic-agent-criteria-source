"""Tests split from tests/test_engineering_principles.py."""

from __future__ import annotations

from pathlib import Path

import pytest
from engineering_principles.gates.drift import record_read
from engineering_principles.gates.iac import find_write_deny_reason
from engineering_principles.gates.iac import record_leave
from engineering_principles.gates.manifest import ManifestError
from engineering_principles.gates.manifest import find_governing_specifications
from engineering_principles.gates.manifest import load_planning_manifest
from engineering_principles.runtime.config import LINTER_CMD_RE
from engineering_principles.runtime.config import TEST_RUNNER_CMD_RE
from engineering_principles.runtime.state import extract_session_id
from engineering_principles.tdd.paths import is_tdd_test_path
from ep_support import _manifest_layer
from ep_support import _module_path
from ep_support import _payload


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ('governed_dirs = "terraform"\n', "governed_dirs"),
        ("governed_dirs = 5\n", "governed_dirs"),
        ("governed_dirs = []\n", "governed_dirs"),
        ('governed_dirs = ["terraform", ""]\n', "governed_dirs"),
    ],
)
def test_manifest_rejects_malformed_governed_dirs(
    manifest_workspace: Path, extra: str, message: str
) -> None:
    """A malformed governed_dirs value is a manifest error, not a crash."""
    manifest = manifest_workspace / "notes" / "planning.manifest.toml"
    body = manifest.read_text(encoding="utf-8")
    head, rest = body.split("\n", 1)
    manifest.write_text(f"{head}\n{extra}{rest}", encoding="utf-8")
    with pytest.raises(ManifestError, match=message):
        load_planning_manifest(manifest)
    payload = _payload(manifest_workspace, session="manifest-session")
    layer = _manifest_layer(manifest_workspace, "example-platform")
    reason = find_write_deny_reason(payload, layer, "locals {}\n", "")
    assert "planning manifest" in (reason or "")


def test_manifest_rejects_specification_entry_that_is_not_a_table(
    manifest_workspace: Path,
) -> None:
    """A scalar entry in specifications is a manifest error, not a crash."""
    manifest = manifest_workspace / "notes" / "planning.manifest.toml"
    manifest.write_text(
        'version = 1\nadjudication = "decisions.md"\nspecifications = ["a"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ManifestError, match=r"specifications\[0\]"):
        load_planning_manifest(manifest)
    payload = _payload(manifest_workspace, session="manifest-session")
    layer = _manifest_layer(manifest_workspace, "example-platform")
    reason = find_write_deny_reason(payload, layer, "locals {}\n", "")
    assert "planning manifest" in (reason or "")


def test_manifest_governed_dir_ignores_workspace_ancestors(
    tmp_path: Path,
) -> None:
    """A governed name above the workspace does not govern the whole tree."""
    workspace = tmp_path / "packer" / "workspace"
    planning = workspace / "notes"
    planning.mkdir(parents=True)
    (planning / "decisions.md").write_text("adjudication\n", encoding="utf-8")
    (planning / "spec.md").write_text("spec\n", encoding="utf-8")
    (planning / "planning.manifest.toml").write_text(
        'version = 1\nadjudication = "decisions.md"\n\n'
        '[[specifications]]\npath = "spec.md"\ngoverns = ["lab/example"]\n',
        encoding="utf-8",
    )
    manifest = load_planning_manifest(planning / "planning.manifest.toml")
    docs = workspace / "lab/example/docs/README.md"
    layer = workspace / "lab/example/terraform/main.tf"
    assert find_governing_specifications(manifest, str(docs)) is None
    assert find_governing_specifications(manifest, str(layer)) is not None


def test_missing_session_does_not_leak_leave(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ephemeral sessions do not share leave state."""
    monkeypatch.delenv("GROK_SESSION_ID", raising=False)
    bare = {"workspaceRoot": str(workspace), "cwd": str(workspace)}
    first_id = extract_session_id(bare)
    second_id = extract_session_id(bare)
    assert first_id != second_id
    assert first_id != "unknown"
    assert second_id != "unknown"
    leave_payload = {
        "hookEventName": "UserPromptSubmit",
        "workspaceRoot": str(workspace),
        "cwd": str(workspace),
    }
    record_leave(leave_payload, "allow generic module")
    other_payload = {
        "hookEventName": "PreToolUse",
        "workspaceRoot": str(workspace),
        "cwd": str(workspace),
    }
    assert "Generic module" in (
        find_write_deny_reason(
            other_payload, _module_path(workspace), "variable x {}", ""
        )
        or ""
    )


def test_allow_generic_module_replaces_legacy_phrases(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only allow generic module grants shared-module authorization."""
    for idx, phrase in enumerate(
        ("leave generic module", "authorized to edit generic")
    ):
        session_id = f"legacy-phrase-{idx}"
        monkeypatch.setenv("GROK_SESSION_ID", session_id)
        payload = _payload(workspace, session=session_id)
        record_leave(payload, phrase)
        reason = find_write_deny_reason(
            payload, _module_path(workspace), "variable x {}", ""
        )
        assert reason is not None
        assert "allow generic module" in reason

    monkeypatch.setenv("GROK_SESSION_ID", "allow-phrase")
    allowed = _payload(workspace, session="allow-phrase")
    planning = workspace / "planning"
    record_read(allowed, str(planning / "decisions.md"))
    record_read(allowed, str(planning / "architecture.md"))
    record_leave(allowed, "allow generic module")
    assert (
        find_write_deny_reason(
            allowed, _module_path(workspace), "variable x {}", ""
        )
        is None
    )


def test_terraform_test_and_lint_patterns_recognized() -> None:
    """Terraform test, fmt, validate, and .tftest.hcl match TDD gates."""
    assert TEST_RUNNER_CMD_RE.search("terraform test") is not None
    assert (
        TEST_RUNNER_CMD_RE.search("terraform -chdir=terraform/modules/foo test")
        is not None
    )
    assert LINTER_CMD_RE.search("terraform fmt -check -recursive") is not None
    assert LINTER_CMD_RE.search("terraform validate") is not None
    assert (
        LINTER_CMD_RE.search("terraform -chdir=terraform/layers/bar validate")
        is not None
    )
    assert is_tdd_test_path("modules/foo/basic.tftest.hcl") is True
