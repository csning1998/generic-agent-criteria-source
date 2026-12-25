"""Red-step scaffolding and stub-only text detection."""

from __future__ import annotations

import ast
import re
import textwrap
from collections.abc import Callable
from pathlib import Path


_C_STYLE_SUFFIXES = frozenset({".go", ".ts", ".tsx", ".js", ".jsx"})


def _is_behavioral_ast_node(node: ast.AST) -> bool:
    """Return True if an AST node represents control flow or logic."""
    if isinstance(
        node,
        (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.Match),
    ):
        return True
    if isinstance(node, ast.Return) and node.value is not None:
        return True
    return isinstance(node, ast.Assign) and isinstance(
        node.value, (ast.BinOp, ast.Call)
    )


def _extract_scaffolding_probe_tokens(
    clean: str,
    is_c_style: bool,
    strip_c_style: Callable[..., str],
    strip_hash: Callable[..., str],
    find_hash_end: Callable[[str, int], int | None],
    find_py_string_end: Callable[[str, int, str], int],
) -> str:
    """Strip comments and string literals for unparseable text fragments."""
    if is_c_style or "//" in clean or "/*" in clean:
        return strip_c_style(clean, keep_strings=False)

    def _extract_masked_string(t: str, i: int, q: str) -> tuple[str, int]:
        return '""', find_py_string_end(t, i, q)

    return strip_hash(
        clean,
        find_comment=find_hash_end,
        quotes=frozenset({'"', "'"}),
        extract_string=_extract_masked_string,
    )


def is_scaffolding_text(
    text: str,
    *,
    path: str,
    strip_c_style: Callable[..., str],
    strip_hash: Callable[..., str],
    find_hash_end: Callable[[str, int], int | None],
    find_py_string_end: Callable[[str, int, str], int],
) -> bool:
    """Return True if text only contains stubs or type declarations."""
    clean = text.strip()
    if not clean:
        return True
    is_c_style = bool(path and Path(path).suffix.lower() in _C_STYLE_SUFFIXES)
    if not is_c_style:
        try:
            tree = ast.parse(textwrap.dedent(clean))
            return not any(
                _is_behavioral_ast_node(node) for node in ast.walk(tree)
            )
        except SyntaxError:
            pass
    stripped = _extract_scaffolding_probe_tokens(
        clean,
        is_c_style,
        strip_c_style,
        strip_hash,
        find_hash_end,
        find_py_string_end,
    )
    if re.search(r"\b(if|elif|while|for|match|case|switch)\b", stripped):
        return False
    return not re.search(r"\breturn\s+[^\n#]+", stripped)
