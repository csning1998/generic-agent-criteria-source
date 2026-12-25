"""Atomic symlink/copy/template writers and path-containment helpers."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from adapter_install.cursor_mdc import render_cursor_mdc
from adapter_install.specs import MODE_COPY
from adapter_install.specs import MODE_CURSOR_MDC
from adapter_install.specs import MODE_TEMPLATE
from adapter_install.specs import resolve_grok_root


def _is_lexically_under_home(home: Path, dest: Path) -> bool:
    try:
        dest.relative_to(home)
    except ValueError:
        return False
    return True


def _has_symlink_in_ancestors(home: Path, dest: Path) -> bool:
    cursor = dest.parent
    home_r = home.resolve()
    while cursor != home and cursor != home_r:
        if cursor.is_symlink():
            return True
        parent = cursor.parent
        if parent == cursor:
            break
        cursor = parent
    return False


def is_dest_parent_under_home(home: Path, dest: Path) -> bool:
    """Return True when dest is lexically inside home without link hops."""
    if not _is_lexically_under_home(home, dest):
        return False
    return not _has_symlink_in_ancestors(home, dest)


def provision_dest_parents(home: Path, dest: Path) -> bool:
    """Create missing non-symlink parent directories under home."""
    cursor = home
    try:
        rel_parts = dest.parent.relative_to(home).parts
    except ValueError:
        return False
    for part in rel_parts:
        cursor = cursor / part
        if cursor.is_symlink():
            return False
        if cursor.exists():
            if not cursor.is_dir():
                return False
            continue
        cursor.mkdir(mode=0o755)
        if cursor.is_symlink() or not cursor.is_dir():
            return False
    return True


def load_file_bytes(path: Path) -> bytes:
    """Read raw file bytes from disk."""
    return path.read_bytes()


def find_local_entries(root: Path) -> tuple[Path, ...]:
    """List entries under root. Directory symlinks are not descended."""
    if root.is_symlink() or not root.is_dir():
        return (root,)
    found: list[Path] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for child in children:
            found.append(child)
            if child.is_dir() and not child.is_symlink():
                stack.append(child)
    return tuple(found)


def find_files(root: Path) -> tuple[Path, ...]:
    """Return sorted regular files under root excluding symlinks."""
    if root.is_file() and not root.is_dir():
        return (root,)
    files = [
        item
        for item in find_local_entries(root)
        if item.is_file() and not item.is_symlink()
    ]
    return tuple(sorted(files))


def render_expected_payload(
    source: Path,
    mode: str,
    *,
    scenario_id: str | None = None,
    grok_root: Path | None = None,
) -> bytes:
    """Return dest bytes for copy-like modes."""
    if mode == MODE_CURSOR_MDC:
        if not scenario_id:
            raise ValueError("cursor render is missing scenario_id")
        return render_cursor_mdc(source, scenario_id=scenario_id)
    if mode == MODE_TEMPLATE:
        root = (grok_root or resolve_grok_root()).resolve()
        raw = source.read_text(encoding="utf-8")
        rendered = raw.replace("__REPO_ROOT__", str(root)).replace(
            "<REPO>", str(root)
        )
        return rendered.encode("utf-8")
    return load_file_bytes(source)


def is_directory_trees_identical(left: Path, right: Path) -> bool:
    """Return True when both paths exist and contain the same file bytes."""
    if left.is_file() and right.is_file():
        return load_file_bytes(left) == load_file_bytes(right)
    if not left.is_dir() or not right.is_dir():
        return False
    left_map = {
        item.relative_to(left).as_posix(): load_file_bytes(item)
        for item in find_files(left)
    }
    right_map = {
        item.relative_to(right).as_posix(): load_file_bytes(item)
        for item in find_files(right)
    }
    return left_map == right_map


def clear_replaceable_tree(dest: Path) -> None:
    """Remove a non-symlink directory tree bottom-up."""
    children = find_local_entries(dest)
    ordered = sorted(children, key=lambda item: len(item.parts), reverse=True)
    for child in ordered:
        if child.is_symlink() or child.is_file():
            child.unlink()
        elif child.is_dir():
            child.rmdir()
    dest.rmdir()


def is_symlink_target(child: Path, source: Path) -> bool:
    """Return True when child is a symlink pointing at source."""
    if not child.is_symlink():
        return False
    try:
        return child.resolve() == source.resolve()
    except OSError:
        return False


def is_identical_entry(child: Path, source: Path) -> bool:
    """Return True when a regular child has the same bytes as source."""
    if child.is_symlink():
        return False
    if child.is_file() and source.is_file():
        return load_file_bytes(child) == load_file_bytes(source)
    if child.is_dir() and source.is_dir():
        return is_directory_trees_identical(child, source)
    return False


def reconcile_skill_entry(child: Path, source: Path) -> None:
    """Replace one skill entry with a symlink pointing at source."""
    if child.is_symlink() or child.is_file():
        child.unlink()
    elif child.is_dir():
        clear_replaceable_tree(child)
    child.symlink_to(source, target_is_directory=source.is_dir())


def reconcile_symlink_target(source: Path, dest: Path) -> None:
    """Replace dest with a symlink pointing at resolved source."""
    if dest.is_dir() and not dest.is_symlink():
        clear_replaceable_tree(dest)
    elif dest.exists() or dest.is_symlink():
        dest.unlink()
    dest.symlink_to(
        source.resolve(),
        target_is_directory=source.is_dir(),
    )


def persist_atomic_copy(
    source: Path,
    dest: Path,
    mode: str,
    *,
    scenario_id: str | None = None,
    grok_root: Path | None = None,
) -> None:
    """Atomically write rendered payload bytes onto dest via os.replace."""
    if dest.is_dir() and not dest.is_symlink():
        clear_replaceable_tree(dest)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(
                render_expected_payload(
                    source,
                    mode,
                    scenario_id=scenario_id,
                    grok_root=grok_root,
                )
            )
        if mode == MODE_COPY and source.stat().st_mode & 0o111:
            tmp.chmod(tmp.stat().st_mode | 0o111)
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
