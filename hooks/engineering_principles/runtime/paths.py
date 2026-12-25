"""Generic path normalization and workspace scope predicates."""

from __future__ import annotations

from pathlib import Path

from engineering_principles.runtime.config import GOVERNED_DIR_PARTS


def normalize_posix(path: str) -> str:
    """Normalize separators to POSIX slashes."""
    return path.replace("\\", "/")


def is_self_path(path: str) -> bool:
    """Return True when the path sits under the owner Grok home."""
    try:
        resolved = Path(path).expanduser().resolve()
        home_grok = (Path.home() / ".grok").resolve()
    except OSError:
        return False
    return resolved.is_relative_to(home_grok)


def is_governed_path(path: str) -> bool:
    """Return True when a path component is a governed tree name."""
    parts = Path(normalize_posix(path)).parts
    return any(part in GOVERNED_DIR_PARTS for part in parts)


def is_iac_path(path: str) -> bool:
    """Return True when a path component is terraform, ansible, or packer."""
    parts = Path(normalize_posix(path)).parts
    return any(part in ("terraform", "ansible", "packer") for part in parts)


def is_ansible_path(path: str) -> bool:
    """Return True when a path component is ansible."""
    return "ansible" in Path(normalize_posix(path)).parts
