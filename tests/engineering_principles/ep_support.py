"""Regression tests for the IaC collaboration hook."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a planning tree and isolate hook state."""
    planning = tmp_path / "planning"
    planning.mkdir()
    (planning / "decisions.md").write_text("adjudication\n", encoding="utf-8")
    (planning / "architecture.md").write_text("overview\n", encoding="utf-8")
    (planning / "architecture_meta-platform.md").write_text(
        "meta-platform\n", encoding="utf-8"
    )
    monkeypatch.setenv(
        "ENGINEERING_PRINCIPLES_STATE_DIR", str(tmp_path / "state")
    )
    monkeypatch.setenv("GROK_SESSION_ID", "test-session")
    monkeypatch.setenv("GROK_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.delenv("ENGINEERING_PRINCIPLES_HOOK", raising=False)
    monkeypatch.delenv("GROK_HOOK_EVENT", raising=False)
    return tmp_path


def _payload(tmp_path: Path, session: str = "test-session") -> dict:
    return {
        "hookEventName": "PreToolUse",
        "sessionId": session,
        "workspaceRoot": str(tmp_path),
        "cwd": str(tmp_path),
    }


def _module_path(tmp_path: Path) -> str:
    return str(
        tmp_path / "meta-platform/terraform/modules/vault-provisioning/"
        "vault-credential/resources.tf"
    )


def _layer_path(tmp_path: Path) -> str:
    return str(
        tmp_path
        / "meta-platform/terraform/layers/platform-harbor-frontend/main.tf"
    )


_MANIFEST = """\
version = 1
adjudication = "decisions.md"

[[specifications]]
path = "architecture/example-platform.md"
governs = ["lab/example-platform"]

[[specifications]]
path = "architecture/example-consumer.md"
governs = ["lab/example-consumer"]
"""


@pytest.fixture
def manifest_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a planning tree that declares its layout in a manifest."""
    planning = tmp_path / "notes"
    (planning / "architecture").mkdir(parents=True)
    (planning / "decisions.md").write_text("adjudication\n", encoding="utf-8")
    for name in ("example-platform", "example-consumer"):
        (planning / "architecture" / f"{name}.md").write_text(
            f"{name}\n", encoding="utf-8"
        )
    (planning / "planning.manifest.toml").write_text(
        _MANIFEST, encoding="utf-8"
    )
    monkeypatch.setenv(
        "ENGINEERING_PRINCIPLES_STATE_DIR", str(tmp_path / "state")
    )
    monkeypatch.setenv("GROK_SESSION_ID", "manifest-session")
    monkeypatch.setenv("GROK_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.delenv("ENGINEERING_PRINCIPLES_HOOK", raising=False)
    monkeypatch.delenv("GROK_HOOK_EVENT", raising=False)
    return tmp_path


def _manifest_layer(tmp_path: Path, repo: str) -> str:
    return str(tmp_path / f"lab/{repo}/terraform/layers/example-layer/main.tf")
