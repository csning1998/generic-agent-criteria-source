"""TDD test/production path classification and git dirty checks."""

from __future__ import annotations

import fnmatch
import os
import subprocess
from pathlib import Path
from pathlib import PurePath

from engineering_principles.runtime.config import TDD_TEST_GLOBS


def is_tdd_test_path(path: str) -> bool:
    """Return True if path matches TDD test patterns."""
    if not path:
        return False
    posix = Path(path).as_posix()
    name = PurePath(posix).name
    parts = PurePath(posix).parts
    if "tests" in parts:
        return True
    for glob in TDD_TEST_GLOBS:
        if fnmatch.fnmatch(name, glob) or fnmatch.fnmatch(posix, glob):
            return True
    return False


def is_tdd_production_path(path: str, workspace_root: Path) -> bool:
    """Return True if path is a governed production file under workspace."""
    if not path:
        return False
    candidate = Path(path).expanduser()
    try:
        resolved = candidate.resolve()
        ws = workspace_root.resolve()
        if not resolved.is_relative_to(ws):
            return False
    except (ValueError, OSError):
        return False
    if is_tdd_test_path(str(resolved)):
        return False
    if ".git" in resolved.parts:
        return False
    if resolved.name.endswith(".d.ts"):
        return False
    suffix = resolved.suffix.lower()
    if suffix in {".py", ".ts", ".tsx", ".go"}:
        return True
    rel_parts = resolved.relative_to(ws).parts
    if suffix in {".tf", ".hcl", ".tofu"}:
        return (
            "terraform" in rel_parts
            and ".terraform" not in rel_parts
            and not resolved.name.endswith(".lock.hcl")
        )
    if suffix in {".yaml", ".yml", ".j2"}:
        return (
            "ansible" in rel_parts
            and "inventory" not in rel_parts
            and not resolved.name.startswith(".")
        )
    return False


def resolve_git_repo_root(path: str, workspace_root: Path) -> Path | None:
    """Find the enclosing git repository root for target path or workspace."""
    candidates: list[Path] = []
    if path:
        raw = Path(path).expanduser()
        target = raw if raw.is_absolute() else workspace_root / raw
        base = Path(os.path.abspath(target))
        candidates.append(base if base.is_dir() else base.parent)
    candidates.append(Path(os.path.abspath(workspace_root)))

    for start in candidates:
        for ancestor in (start, *start.parents):
            if (ancestor / ".git").exists():
                return ancestor
    return None


def is_git_dirty_path(path: str, workspace_root: Path) -> bool:
    """Return True if path contains uncommitted or untracked changes in git."""
    repo_root = resolve_git_repo_root(path, workspace_root)
    if repo_root is None:
        return True
    raw = Path(path).expanduser()
    target = raw if raw.is_absolute() else workspace_root / raw
    target_arg = os.path.abspath(target)
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "--", target_arg],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
        if proc.returncode != 0:
            return True
        return bool(proc.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return True
