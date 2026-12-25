"""Tests split from tests/test_install_adapters.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from adapter_install.install import MODE_COPY
from adapter_install.install import MODE_SYMLINK
from adapter_install.install import MODE_TEMPLATE
from adapter_install.install import SPECS
from adapter_install.install import AdapterSpec
from adapter_install.install import inspect_all_specs
from adapter_install.install import reconcile_all_specs
from adapter_install.install import reconcile_spec
from adapter_install.install import render_expected_payload
from adapter_install.install import resolve_dest
from install_support import _repo_root


def test_reconcile_spec_cleans_up_tmp_on_replace_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression for !16.

    A failure between write and replace must not leak the
    `.name.tmp*` scratch file at the destination.
    """
    grok_root = tmp_path / "grok"
    grok_root.mkdir()
    source = grok_root / "src.txt"
    source.write_text("hello\n")
    home = tmp_path / "home"
    dest_dir = home / ".claude"
    dest_dir.mkdir(parents=True)
    spec = AdapterSpec(source="src.txt", dest=".claude/target", mode=MODE_COPY)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated os.replace failure")

    monkeypatch.setattr("adapter_install.fs_ops.os.replace", _boom)
    with pytest.raises(RuntimeError, match="simulated os.replace failure"):
        reconcile_spec(grok_root, home, spec)
    leaked = [p for p in dest_dir.iterdir() if ".tmp" in p.name]
    assert leaked == []
    assert not (dest_dir / "target").exists()


def test_reconcile_spec_dir_dest_under_copy_mode_is_left_untouched(
    tmp_path: Path,
) -> None:
    """A real directory at a copy-mode dest is reported unexpected-type.

    The state machine gates reconcile_spec before its atomic-replace branch,
    leaving no tree-removal path for a non-symlink directory dest.
    """
    grok_root = tmp_path / "grok"
    grok_root.mkdir()
    source = grok_root / "src.txt"
    source.write_text("hello\n")
    home = tmp_path / "home"
    dest = home / ".claude" / "target"
    dest.mkdir(parents=True)
    (dest / "inner.txt").write_text("leftover\n")
    spec = AdapterSpec(source="src.txt", dest=".claude/target", mode=MODE_COPY)

    result = reconcile_spec(grok_root, home, spec)

    assert result == "unexpected-type"
    assert dest.is_dir()
    assert (dest / "inner.txt").read_text() == "leftover\n"


@pytest.mark.parametrize(
    ("source", "dest", "mode"),
    [
        ("hooks/adapters/skills", ".agents/skills", MODE_SYMLINK),
        ("skills", ".grok/skills", MODE_SYMLINK),
        ("skills", ".gemini/config/skills", MODE_SYMLINK),
    ],
)
def test_skills_specs_matrix(source: str, dest: str, mode: str) -> None:
    """Skills adapter specs register source, dest, and mode."""
    specs = [spec for spec in SPECS if spec.dest == dest]
    assert len(specs) == 1
    assert specs[0].source == source
    assert specs[0].mode == mode


@pytest.mark.parametrize(
    ("dest_rel", "expected_type"),
    [
        (".agents/skills", "dir_symlink"),
        (".grok/skills", "dir_with_child_symlinks"),
        (".gemini/config/skills", "dir_with_child_symlinks"),
    ],
)
def test_skills_reconciled_matrix(
    tmp_path: Path, dest_rel: str, expected_type: str
) -> None:
    """Harness skills destinations materialize according to target type."""
    home = tmp_path / "home"
    home.mkdir()
    assert reconcile_all_specs(_repo_root(), home) == 0
    target = home / dest_rel
    if expected_type == "dir_symlink":
        assert target.is_symlink()
        assert target.is_dir()
    elif expected_type == "dir_with_child_symlinks":
        assert target.is_dir()
        assert not target.is_symlink()
        assert any(child.is_symlink() for child in target.iterdir())


def test_reconcile_skills_directory_preserves_existing_foreign_skills(
    tmp_path: Path,
) -> None:
    """Foreign skills in .gemini/config/skills are preserved."""
    home = tmp_path / "home"
    spec = next(s for s in SPECS if s.dest == ".gemini/config/skills")
    dest = resolve_dest(home, spec)
    dest.mkdir(parents=True)
    existing_skill = dest / "existing-custom-skill"
    existing_skill.mkdir()
    (existing_skill / "SKILL.md").write_text("custom\n", encoding="utf-8")
    assert reconcile_spec(_repo_root(), home, spec) == "applied"
    assert (dest / "existing-custom-skill" / "SKILL.md").is_file()
    assert (dest / "skill-layer-yt-dlp").is_symlink()


def test_inspect_all_specs_prints_dests_sorted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Check output lists every dest in sorted path order."""
    inspect_all_specs(_repo_root(), tmp_path)
    lines = capsys.readouterr().out.splitlines()
    printed = [line.split()[1].rstrip(":") for line in lines]
    assert printed == sorted(spec.dest for spec in SPECS)


def test_inspect_all_specs_prints_aligned_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A dest with no drift is labeled ALIGNED."""
    home = tmp_path / "home"
    home.mkdir()
    assert reconcile_all_specs(_repo_root(), home) == 0
    capsys.readouterr()
    assert inspect_all_specs(_repo_root(), home) == 0
    lines = capsys.readouterr().out.splitlines()
    assert {line.split()[0] for line in lines} == {"ALIGNED"}


def test_reconcile_all_specs_prints_sorted_past_tense_labels(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Apply output is sorted by dest and labels the completed outcome."""
    home = tmp_path / "home"
    home.mkdir()
    assert reconcile_all_specs(_repo_root(), home) == 0
    applied = capsys.readouterr().out.splitlines()
    assert [line.split()[1] for line in applied] == sorted(
        spec.dest for spec in SPECS
    )
    assert {line.split()[0] for line in applied} == {"APPLIED"}
    assert reconcile_all_specs(_repo_root(), home) == 0
    skipped = capsys.readouterr().out.splitlines()
    assert {line.split()[0] for line in skipped} == {"SKIPPED"}


def test_reconcile_all_specs_prints_aborted_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A blocked dest is reported with the past tense label."""
    home = tmp_path / "home"
    dest = home / ".agents" / "AGENTS.md"
    dest.parent.mkdir(parents=True)
    dest.write_text("owner edit\n", encoding="utf-8")
    assert reconcile_all_specs(_repo_root(), home) == 1
    assert (
        "ABORTED .agents/AGENTS.md: regular-differs" in capsys.readouterr().out
    )


def test_install_renders_agy_hooks_json(tmp_path: Path) -> None:
    """The Antigravity hooks.json template renders with absolute repo root."""
    grok_root = _repo_root()
    home = tmp_path / "home"
    home.mkdir()
    spec = AdapterSpec(
        source="hooks/adapters/antigravity/hooks.json",
        dest=".gemini/config/hooks.json",
        mode=MODE_TEMPLATE,
    )
    result = reconcile_spec(grok_root, home, spec)
    assert result == "applied"
    dest = home / ".gemini" / "config" / "hooks.json"
    assert dest.is_file()
    data = json.loads(dest.read_text(encoding="utf-8"))
    assert "gacs-engineering-principles" in data
    hook_cfg = data["gacs-engineering-principles"]
    cmd = hook_cfg["PreToolUse"][0]["hooks"][0]["command"]
    assert str(grok_root.resolve()) in cmd
    assert "__REPO_ROOT__" not in cmd
    assert "<REPO>" not in cmd


def test_render_expected_payload_template_quotes_path_with_spaces(
    tmp_path: Path,
) -> None:
    """Template rendering preserves ' path when repo root contains spaces."""
    source = _repo_root() / "hooks/adapters/antigravity/hooks.json"
    spaced_root = tmp_path / "path with spaces"
    payload_bytes = render_expected_payload(
        source, MODE_TEMPLATE, grok_root=spaced_root
    )
    data = json.loads(payload_bytes.decode("utf-8"))
    cmd = data["gacs-engineering-principles"]["SessionStart"][0]["command"]
    assert str(spaced_root.resolve()) in cmd
    assert (
        f"'{spaced_root.resolve()}/hooks/bin/engineering-principles.py'" in cmd
    )


def test_install_agy_hooks_json_registers_ask_question_and_pre_invocation(
    tmp_path: Path,
) -> None:
    """Antigravity hooks.json gates ask_question and registers PreInvocation."""
    grok_root = _repo_root()
    home = tmp_path / "home"
    home.mkdir()
    spec = AdapterSpec(
        source="hooks/adapters/antigravity/hooks.json",
        dest=".gemini/config/hooks.json",
        mode=MODE_TEMPLATE,
    )
    assert reconcile_spec(grok_root, home, spec) == "applied"
    data = json.loads(
        (home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8")
    )
    cfg = data["gacs-engineering-principles"]
    assert "ask_question" in cfg["PreToolUse"][0]["matcher"]
    assert "PreInvocation" in cfg
    assert cfg["PreInvocation"][0]["command"].startswith(
        "GROK_HOOK_EVENT=PreInvocation "
    )
    assert "PostInvocation" in cfg
    assert cfg["PostInvocation"][0]["command"].startswith(
        "GROK_HOOK_EVENT=PostInvocation "
    )
