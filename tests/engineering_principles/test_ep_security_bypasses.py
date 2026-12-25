"""Regression tests for security and gate-bypass findings on MR !45."""

from __future__ import annotations

from pathlib import Path

import pytest
from engineering_principles.gates.iac import has_generic_leave_cover
from engineering_principles.gates.iac import is_consumer_layer
from engineering_principles.gates.iac import is_secret_mint_layer
from engineering_principles.gates.sql import find_iac_sql_reason
from engineering_principles.gates.sql import find_mutating_sql_file_reason
from engineering_principles.gates.stateless import resolve_skill_module_paths
from engineering_principles.runtime.paths import is_self_path
from engineering_principles.tdd.paths import is_tdd_production_path


def test_is_self_path_rejects_traversal_and_symlink_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Path traversal and symlinks out of ~/.grok must not bypass gates."""
    grok = tmp_path / ".grok"
    grok.mkdir()
    outside = tmp_path / "repo" / "terraform" / "modules" / "vpc" / "main.tf"
    outside.parent.mkdir(parents=True)
    outside.write_text("locals {}\n", encoding="utf-8")
    escape_link = grok / "escape.tf"
    escape_link.symlink_to(outside)

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert is_self_path(str(grok / "hooks" / "x.py")) is True
    assert (
        is_self_path("~/.grok/../repo/terraform/modules/vpc/main.tf") is False
    )
    assert is_self_path(str(escape_link)) is False


def test_layer_and_generic_leave_checks_resolve_traversal(
    tmp_path: Path,
) -> None:
    """Traversal paths must not evade consumer-layer or module-leave checks."""
    layers = tmp_path / "terraform" / "layers"
    app_file = layers / "app" / "main.tf"
    app_file.parent.mkdir(parents=True)
    app_file.write_text("locals {}\n", encoding="utf-8")
    (layers / "vault").mkdir()
    traversal_layer = str(layers / "vault" / ".." / "app" / "main.tf")
    assert is_secret_mint_layer(traversal_layer) is False
    assert is_consumer_layer(traversal_layer) is True

    roles = tmp_path / "ansible" / "roles"
    allowed = roles / "utils_allowed" / "tasks" / "main.yml"
    restricted = roles / "utils_restricted" / "tasks" / "main.yml"
    allowed.parent.mkdir(parents=True)
    restricted.parent.mkdir(parents=True)
    allowed.write_text("---\n", encoding="utf-8")
    restricted.write_text("---\n", encoding="utf-8")
    state = {"generic_leave": True, "generic_leave_modules": ["utils_allowed"]}
    assert has_generic_leave_cover(state, str(allowed)) is True
    traversal_role = str(
        roles
        / "utils_allowed"
        / ".."
        / "utils_restricted"
        / "tasks"
        / "main.yml"
    )
    assert has_generic_leave_cover(state, traversal_role) is False


def test_is_tdd_production_path_resolves_traversal(tmp_path: Path) -> None:
    """Traversal through tests/.. must still classify production files."""
    src_file = tmp_path / "src" / "app.py"
    src_file.parent.mkdir(parents=True)
    src_file.write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    test_file = tmp_path / "tests" / "test_app.py"
    test_file.write_text("assert True\n", encoding="utf-8")

    assert is_tdd_production_path(str(test_file), tmp_path) is False
    trav = str(tmp_path / "tests" / ".." / "src" / "app.py")
    assert is_tdd_production_path(trav, tmp_path) is True


def test_sql_gate_catches_code_after_block_comment_close() -> None:
    """Mutating SQL following */ on the same line must be denied."""
    inline_sql = "/* */ ALTER USER admin WITH PASSWORD 'x';\n"
    assert find_mutating_sql_file_reason("scripts/fix.sql", inline_sql, "")

    multiline_end = "/*\ncomment */ DROP TABLE users;\n"
    assert find_mutating_sql_file_reason("scripts/fix.sql", multiline_end, "")

    comment_only = "/*\n  DROP TABLE users;\n*/\nSELECT 1;\n"
    assert (
        find_mutating_sql_file_reason("scripts/query.sql", comment_only, "")
        is None
    )


def test_sql_doc_exception_does_not_suppress_entire_file() -> None:
    """A prohibition mention must not silence mutating SQL on other lines."""
    iac_text = (
        "# do not use psql\nlocals { cmd = \"psql -c 'ALTER USER a'\" }\n"
    )
    assert find_iac_sql_reason("terraform/main.tf", iac_text, "") is not None

    script_text = 'echo "forbid psql"\npsql -c "ALTER USER a"\n'
    assert (
        find_mutating_sql_file_reason("scripts/fix.sh", script_text, "")
        is not None
    )

    doc_only_iac = "# do not use psql\nlocals { ok = true }\n"
    assert find_iac_sql_reason("terraform/main.tf", doc_only_iac, "") is None


def test_resolve_skill_module_paths_handles_symlink_and_relative(
    tmp_path: Path,
) -> None:
    """Symlinks and relative writes inside skill-module-* must resolve."""
    mod_dir = tmp_path / "skill-module-demo"
    mod_dir.mkdir()
    mod_file = mod_dir / "SKILL.md"
    mod_file.write_text("clean\n", encoding="utf-8")
    symlink = tmp_path / "alias.md"
    symlink.symlink_to(mod_file)

    expected = [str(mod_file.resolve())]
    assert (
        resolve_skill_module_paths(
            str(symlink), "", cwd=str(tmp_path), workspace=str(tmp_path)
        )
        == expected
    )
    assert (
        resolve_skill_module_paths(
            "SKILL.md", "", cwd=str(mod_dir), workspace=str(tmp_path)
        )
        == expected
    )
