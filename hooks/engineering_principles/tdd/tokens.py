"""AST/comment/string stripping, non-behavioral diff, and stub detection."""

from __future__ import annotations

import ast
import io
import re
import textwrap
import tokenize
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engineering_principles.runtime.payload import extract_tool_edit_pairs
from engineering_principles.runtime.payload import find_content_edit_pair


def _find_string_literal_end(
    text: str,
    start: int,
    quote: str,
    *,
    escape_backtick: bool = True,
) -> int:
    """Return index immediately after a quoted string literal."""
    idx = start + 1
    length = len(text)
    allow_escape = quote != "`" or escape_backtick
    while idx < length:
        ch = text[idx]
        if allow_escape and ch == "\\":
            idx += 2
            continue
        if ch == quote:
            return idx + 1
        idx += 1
    return length


def _find_c_style_comment_end(text: str, idx: int) -> int | None:
    """Return end index of // or /* */ comment at idx, or None."""
    nxt = text[idx + 1] if idx + 1 < len(text) else ""
    if text[idx] != "/" or nxt not in {"/", "*"}:
        return None
    if nxt == "/":
        end = text.find("\n", idx + 2)
        return len(text) if end == -1 else end
    end = text.find("*/", idx + 2)
    return len(text) if end == -1 else end + 2


def _find_hash_comment_end(text: str, idx: int) -> int | None:
    """Return end index of # comment at idx, or None."""
    if text[idx] != "#":
        return None
    end = text.find("\n", idx + 1)
    return len(text) if end == -1 else end


def _find_python_string_end(text: str, idx: int, quote: str) -> int:
    """Return end index after a single- or triple-quoted Python string."""
    if text[idx : idx + 3] == quote * 3:
        end = text.find(quote * 3, idx + 3)
        return len(text) if end == -1 else end + 3
    return _find_string_literal_end(text, idx, quote)


def _record_collapsed_code(parts: list[str], code_buf: list[str]) -> None:
    """Collapse whitespace in code_buf, append to parts, and reset."""
    chunk = " ".join("".join(code_buf).split())
    if chunk:
        parts.append(chunk)
    code_buf.clear()


def _extract_c_style_string_token(
    text: str,
    idx: int,
    quote: str,
    *,
    keep_strings: bool,
    escape_backtick: bool,
) -> tuple[str, int]:
    """Extract a quoted C-style string token and its end offset."""
    end = _find_string_literal_end(
        text, idx, quote, escape_backtick=escape_backtick
    )
    token = text[idx:end] if keep_strings else '""'
    return token, end


def _extract_python_string_token(
    text: str, idx: int, quote: str
) -> tuple[str, int]:
    """Extract a quoted Python string token and its end offset."""
    end = _find_python_string_end(text, idx, quote)
    return text[idx:end], end


def _extract_comment_stripped_tokens(
    text: str,
    *,
    find_comment: Callable[[str, int], int | None],
    quotes: frozenset[str],
    extract_string: Callable[[str, int, str], tuple[str, int]],
) -> str:
    """Strip comments and collapse non-string whitespace via callbacks."""
    parts: list[str] = []
    code_buf: list[str] = []
    idx = 0
    length = len(text)
    while idx < length:
        comment_end = find_comment(text, idx)
        if comment_end is not None:
            code_buf.append(" ")
            idx = comment_end
            continue
        ch = text[idx]
        if ch in quotes:
            _record_collapsed_code(parts, code_buf)
            token, idx = extract_string(text, idx, ch)
            parts.append(token)
            continue
        code_buf.append(ch)
        idx += 1
    _record_collapsed_code(parts, code_buf)
    return " ".join(parts)


def _extract_c_style_code_tokens(
    text: str,
    *,
    keep_strings: bool = True,
    escape_backtick: bool = True,
) -> str:
    """Strip // and /* */ comments and collapse non-string whitespace."""
    return _extract_comment_stripped_tokens(
        text,
        find_comment=_find_c_style_comment_end,
        quotes=frozenset({'"', "'", "`"}),
        extract_string=lambda t, i, q: _extract_c_style_string_token(
            t, i, q, keep_strings=keep_strings, escape_backtick=escape_backtick
        ),
    )


def _is_docstring_stmt(node: ast.stmt) -> bool:
    """Return True if node is a standalone string expression."""
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _is_leading_triple_quoted(source: str) -> bool:
    """Return True if first non-comment Python line opens a triple quote."""
    for line in source.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        return stripped.startswith(('"""', "'''"))
    return False


def _is_module_docstring(node: ast.Module, source: str) -> bool:
    """Return True if module begins with a removable docstring node."""
    if not node.body or not _is_docstring_stmt(node.body[0]):
        return False
    return len(node.body) > 1 or _is_leading_triple_quoted(source)


def _derive_ast_without_docstrings(tree: ast.AST, source: str) -> ast.AST:
    """Strip docstring Expr nodes from Python module, class, and def AST."""
    doc_owners = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for node in ast.walk(tree):
        is_owner_doc = (
            isinstance(node, doc_owners)
            and bool(node.body)
            and _is_docstring_stmt(node.body[0])
        )
        is_mod_doc = isinstance(node, ast.Module) and _is_module_docstring(
            node, source
        )
        if is_owner_doc or is_mod_doc:
            node.body = node.body[1:]
    return tree


def _extract_hash_comment_stripped_tokens(text: str) -> str:
    """Strip # comments outside quotes and collapse non-string spaces."""
    return _extract_comment_stripped_tokens(
        text,
        find_comment=_find_hash_comment_end,
        quotes=frozenset({'"', "'"}),
        extract_string=_extract_python_string_token,
    )


def _extract_python_code_tokens(text: str) -> str:
    """Normalize Python code by stripping comments, docstrings, and format."""
    dedented = textwrap.dedent(text)
    try:
        tree = ast.parse(dedented)
    except SyntaxError:
        pass
    else:
        _derive_ast_without_docstrings(tree, dedented)
        return ast.dump(tree, include_attributes=False)

    skip_types = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
    try:
        tokens = [
            f"{tok.type}:{tok.string}"
            for tok in tokenize.generate_tokens(io.StringIO(dedented).readline)
            if tok.type not in skip_types
        ]
        return " ".join(tokens)
    except tokenize.TokenError:
        return _extract_hash_comment_stripped_tokens(dedented)


def _normalize_code_for_diff(path: str, text: str) -> str:
    """Normalize source text to executable tokens according to file suffix."""
    suffix = Path(path).suffix.lower()
    if suffix == ".py":
        return _extract_python_code_tokens(text)
    if suffix == ".go":
        return _extract_c_style_code_tokens(
            text, keep_strings=True, escape_backtick=False
        )
    if suffix in {".ts", ".tsx", ".js", ".jsx"}:
        return _extract_c_style_code_tokens(
            text, keep_strings=True, escape_backtick=True
        )
    return " ".join(text.split())


def is_non_behavioral_edit(path: str, before: str, after: str) -> bool:
    """Return True if edit only alters comments, docstrings, or whitespace."""
    if not path:
        return False
    return _normalize_code_for_diff(path, before) == _normalize_code_for_diff(
        path, after
    )


def _load_file_text(path: str) -> str:
    """Return UTF-8 file contents when path is an existing regular file."""
    try:
        candidate = Path(path)
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    except OSError:
        pass
    return ""


def _derive_contextual_pair(
    current: str, pairs: list[tuple[str, str]]
) -> tuple[str, str] | None:
    """Derive full (before, after) file text from edit pairs."""
    if not current or not pairs:
        return None
    if all(old and old in current for old, _ in pairs):
        after = current
        for old, new in pairs:
            after = after.replace(old, new)
        return current, after
    if all(new and new in current for _, new in pairs):
        before = current
        for old, new in pairs:
            before = before.replace(new, old)
        return before, current
    return None


def is_non_behavioral_tool_edit(
    path: str,
    tool_input_data: dict[str, Any],
    *,
    before_fallback: str = "",
) -> bool:
    """Return True when all tool edit pairs leave executable tokens intact."""
    pairs = extract_tool_edit_pairs(
        tool_input_data, before_fallback=before_fallback
    )
    if not pairs or all(not b and not a for b, a in pairs):
        return False
    if find_content_edit_pair(tool_input_data, before_fallback) is None:
        contextual = _derive_contextual_pair(_load_file_text(path), pairs)
        if contextual is not None:
            return is_non_behavioral_edit(path, contextual[0], contextual[1])
    return all(is_non_behavioral_edit(path, b, a) for b, a in pairs)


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


def _extract_scaffolding_probe_tokens(clean: str, is_c_style: bool) -> str:
    """Strip comments and string literals for unparseable text fragments."""
    if is_c_style or "//" in clean or "/*" in clean:
        return _extract_c_style_code_tokens(clean, keep_strings=False)
    return _extract_comment_stripped_tokens(
        clean,
        find_comment=_find_hash_comment_end,
        quotes=frozenset({'"', "'"}),
        extract_string=lambda t, i, q: (
            '""',
            _find_python_string_end(t, i, q),
        ),
    )


def is_scaffolding_only_text(text: str, *, path: str = "") -> bool:
    """Return True if text only contains stubs or type declarations."""
    clean = text.strip()
    if not clean:
        return True
    c_style_suffixes = {".go", ".ts", ".tsx", ".js", ".jsx"}
    is_c_style = bool(path and Path(path).suffix.lower() in c_style_suffixes)
    if not is_c_style:
        try:
            tree = ast.parse(textwrap.dedent(clean))
            return not any(
                _is_behavioral_ast_node(node) for node in ast.walk(tree)
            )
        except SyntaxError:
            pass
    stripped = _extract_scaffolding_probe_tokens(clean, is_c_style)
    if re.search(r"\b(if|elif|while|for|match|case|switch)\b", stripped):
        return False
    return not re.search(r"\breturn\s+[^\n#]+", stripped)
