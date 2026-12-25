"""Tests for resolving a context docs_root from contexts.toml."""

from __future__ import annotations

from pathlib import Path


def _write_files(root: Path, names: tuple[str, ...]) -> None:
    """Create names as files directly under root."""
    root.mkdir(parents=True)
    for name in names:
        (root / name).write_text(name + "\n", encoding="utf-8")


def _write_section(
    path: Path, context_id: str, docs_root: str, required: tuple[str, ...]
) -> None:
    """Append one context table to path."""
    listed = ", ".join(f'"{name}"' for name in required)
    block = (
        f"[context.{context_id}]\n"
        f'docs_root = "{docs_root}"\n'
        f"required = [{listed}]\n"
    )
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text(existing + block, encoding="utf-8")
