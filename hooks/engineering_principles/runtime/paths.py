"""Generic path normalization and workspace scope predicates."""

from __future__ import annotations

import os
from pathlib import Path

from engineering_principles.runtime.config import GOVERNED_DIR_PARTS


def normalize_posix(path: str) -> str:
    """Normalize separators to POSIX slashes."""
    return path.replace("\\", "/")


def is_self_path(path: str) -> bool:
    """Return True when the path sits under the owner Grok home."""
    expanded = str(Path(path).expanduser())
    home_grok = str(Path.home() / ".grok")
    return expanded.startswith(home_grok + os.sep) or expanded == home_grok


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
