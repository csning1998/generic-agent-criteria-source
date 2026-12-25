"""Regression tests for dangling symlinks in adapter_install.fs_ops."""

from __future__ import annotations

from pathlib import Path

from adapter_install.fs_ops import is_dest_parent_under_home
from adapter_install.fs_ops import provision_dest_parents


def test_is_dest_parent_under_home_rejects_dangling_symlink(
    tmp_path: Path,
) -> None:
    """Dangling symlink ancestors must fail home containment checks."""
    home = tmp_path / "home"
    home.mkdir()
    dangling = home / "broken"
    dangling.symlink_to(tmp_path / "missing-target")
    dest = dangling / "sub" / "file.py"
    assert is_dest_parent_under_home(home, dest) is False


def test_provision_dest_parents_returns_false_on_dangling_symlink(
    tmp_path: Path,
) -> None:
    """Dangling symlink ancestors must return False rather than raise."""
    home = tmp_path / "home"
    home.mkdir()
    dangling = home / "broken"
    dangling.symlink_to(tmp_path / "missing-target")
    dest = dangling / "sub" / "file.py"
    assert provision_dest_parents(home, dest) is False
