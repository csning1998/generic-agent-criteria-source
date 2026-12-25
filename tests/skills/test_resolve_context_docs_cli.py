"""Tests split from tests/test_resolve_context_docs.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from context_docs.resolve import main
from context_docs.resolve import resolve_catalog_skill_sources
from context_docs.resolve import resolve_catalog_socket
from resolve_support import _write_files


def test_main_with_workspace_root_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The CLI accepts --workspace-root and resolves against the workspace."""
    workspace = tmp_path / "workspace"
    agents_dir = workspace / ".agents"
    agents_dir.mkdir(parents=True)
    contract_dir = workspace / "contract"
    _write_files(contract_dir, ("alpha.md",))
    ws_catalog = agents_dir / "contexts.toml"
    ws_catalog.write_text(
        '[context.ws]\ndocs_root = "contract"\nrequired = ["alpha.md"]\n',
        encoding="utf-8",
    )
    code = main(["--context", "ws", "--workspace-root", str(workspace)])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["context_id"] == "ws"
    assert payload["docs_root"] == str(contract_dir.resolve())


@pytest.mark.parametrize("scenario", ["valid", "traversal"])
@pytest.mark.parametrize("target", ["socket", "skill_sources"])
def test_resolve_catalog_skills_path_matrix(
    tmp_path: Path, scenario: str, target: str
) -> None:
    """Skills path resolves against workspace and rejects traversal escapes."""
    workspace = tmp_path / "workspace"
    agents_dir = workspace / ".agents"
    agents_dir.mkdir(parents=True)
    outside_dir = tmp_path / "outside_skills"
    outside_dir.mkdir(parents=True)
    (outside_dir / "skill-sample").mkdir(parents=True)

    skills_dir = workspace / "custom-skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / "skill-sample").mkdir(parents=True)

    is_valid = scenario == "valid"
    raw_path = "custom-skills" if is_valid else "../../outside_skills"

    config = agents_dir / "contexts.toml"
    config.write_text(
        "[socket.media-sequence]\n"
        'pack = "ws-pack"\n'
        'skill = "skill-sample"\n'
        "\n"
        "[context.ws-pack]\n"
        f'skills_path = "{raw_path}"\n'
        'skills = ["skill-sample"]\n',
        encoding="utf-8",
    )

    if target == "socket":
        result = resolve_catalog_socket(config, "media-sequence")
        if is_valid:
            assert result["ok"] is True
            assert result["skills_path"] == str(skills_dir.resolve())
        else:
            assert result["ok"] is False
            assert result["skills_path"] is None
            assert result["error"] == "skills_path directory is absent"
    else:
        sources = resolve_catalog_skill_sources(config)
        if is_valid:
            assert isinstance(sources, dict)
            assert (
                sources.get("skill-sample")
                == (skills_dir / "skill-sample").resolve()
            )
        else:
            assert sources == "skills_path directory is absent"
