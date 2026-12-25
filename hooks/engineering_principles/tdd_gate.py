"""Test-Driven Development (TDD) gate and state machine enforcement (§ 202)."""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import io
import os
import re
import subprocess
import textwrap
import tokenize
from collections.abc import Callable
from pathlib import Path
from pathlib import PurePath
from typing import Any

from engineering_principles.config import COMPOSITE_VERIFY_CMD_RE
from engineering_principles.config import GREEN_AUTH_RE
from engineering_principles.config import GREEN_NEGATION_RE
from engineering_principles.config import GREEN_QUESTION_RE
from engineering_principles.config import LINTER_CMD_RE
from engineering_principles.config import MUTATING_TOOLS
from engineering_principles.config import QUOTED_SPAN_RE
from engineering_principles.config import TDD_TEST_GLOBS
from engineering_principles.config import TEST_RUNNER_CMD_RE
from engineering_principles.payload import extract_command
from engineering_principles.payload import extract_tool_input
from engineering_principles.payload import load_command_execution_outcome
from engineering_principles.payload import load_latest_user_request_record
from engineering_principles.state import load_state
from engineering_principles.state import persist_state
from engineering_principles.state import resolve_workspace_root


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
    if not path or is_tdd_test_path(path):
        return False
    candidate = Path(path).expanduser()
    try:
        resolved = candidate.resolve()
        ws = workspace_root.resolve()
        if not resolved.is_relative_to(ws):
            return False
    except (ValueError, OSError):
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
        if (
            isinstance(node, doc_owners)
            and node.body
            and _is_docstring_stmt(node.body[0])
        ):
            node.body = node.body[1:]
        elif isinstance(node, ast.Module) and _is_module_docstring(
            node, source
        ):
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


def _extract_chunk_edit_pairs(chunks: list[Any]) -> list[tuple[str, str]]:
    """Extract (before, after) pairs from multi-replace chunks."""
    pairs: list[tuple[str, str]] = []
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        old = chunk.get("TargetContent") or chunk.get("old_string") or ""
        new = chunk.get("ReplacementContent") or chunk.get("new_string") or ""
        if isinstance(old, str) and isinstance(new, str):
            pairs.append((old, new))
    return pairs


def _find_single_edit_pair(
    tool_input_data: dict[str, Any],
) -> tuple[str, str] | None:
    """Return a single (before, after) pair from block-edit keys."""
    for old_key, new_key in (
        ("old_string", "new_string"),
        ("TargetContent", "ReplacementContent"),
        ("Target", "Replacement"),
    ):
        old_val = tool_input_data.get(old_key)
        new_val = tool_input_data.get(new_key)
        if isinstance(old_val, str) or isinstance(new_val, str):
            return (
                old_val if isinstance(old_val, str) else "",
                new_val if isinstance(new_val, str) else "",
            )
    return None


def _find_content_edit_pair(
    tool_input_data: dict[str, Any],
    before_fallback: str,
) -> tuple[str, str] | None:
    """Return a (before, after) pair from whole-file content keys."""
    for content_key in ("content", "contents", "CodeContent", "Content"):
        val = tool_input_data.get(content_key)
        if isinstance(val, str):
            prior = "" if tool_input_data.get("Append") else before_fallback
            return prior, val
    return None


def _extract_tool_edit_pairs(
    tool_input_data: dict[str, Any],
    *,
    before_fallback: str = "",
) -> list[tuple[str, str]]:
    """Extract (before, after) text pairs from a mutating tool payload."""
    chunks = tool_input_data.get("ReplacementChunks")
    if isinstance(chunks, list):
        return _extract_chunk_edit_pairs(chunks)
    single = _find_single_edit_pair(tool_input_data)
    if single is not None:
        return [single]
    content = _find_content_edit_pair(tool_input_data, before_fallback)
    return [content] if content is not None else []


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
    pairs = _extract_tool_edit_pairs(
        tool_input_data, before_fallback=before_fallback
    )
    if not pairs:
        return False
    if all(not b and not a for b, a in pairs):
        return False
    if _find_content_edit_pair(tool_input_data, before_fallback) is None:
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


def is_affirmative_green_authorization(prompt: str) -> bool:
    """Return True if prompt affirms green transition outside quotes."""
    if not prompt or not prompt.strip():
        return False
    unquoted = QUOTED_SPAN_RE.sub(" ", prompt)
    clauses = re.split(r"(?<=[？?。\n!！;；,，])\s*", unquoted)
    for clause in clauses:
        text = clause.strip()
        if not text or not GREEN_AUTH_RE.search(text):
            continue
        if GREEN_NEGATION_RE.search(text) or GREEN_QUESTION_RE.search(text):
            continue
        return True
    return False


def _compute_auth_key(prompt: str, turn_key: str) -> str:
    """Compute a stable deduplication key for one owner authorization."""
    if turn_key:
        return turn_key
    digest = hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()[:16]
    return f"raw:{digest}"


def record_tdd_prompt_authorization(
    payload: dict[str, Any], prompt: str, *, turn_key: str = ""
) -> bool:
    """Record owner green authorization when affirmative and unconsumed."""
    if not is_affirmative_green_authorization(prompt):
        return False
    state = load_state(payload)
    stage = state.get("tdd_stage", "idle")
    if stage not in {
        "red_verified",
        "red_pending_verification",
    }:
        return False
    auth_key = _compute_auth_key(prompt, turn_key)
    consumed = [str(item) for item in state.get("tdd_consumed_auth_keys", [])]
    if auth_key in consumed:
        return False
    state["tdd_stage"] = "green_authorized"
    state["tdd_tests_passed_in_green"] = False
    state["tdd_lint_verified"] = False
    state["tdd_prod_mutated_in_green"] = False
    consumed.append(auth_key)
    state["tdd_consumed_auth_keys"] = consumed[-20:]
    persist_state(payload, state)
    return True


def find_tdd_write_deny_reason(
    payload: dict[str, Any],
    path: str,
    text: str,
    *,
    before: str = "",
) -> str | None:
    """Return deny reason if writing production code violates TDD stages."""
    if not path:
        return None
    workspace_root = resolve_workspace_root(payload)
    if not is_tdd_production_path(path, workspace_root):
        return None

    reconcile_tdd_pending_commands(payload)
    state = load_state(payload)
    stage = state.get("tdd_stage", "idle")
    if stage in {"idle", "green_authorized", "green_verified"}:
        return None

    prompt, turn_key = load_latest_user_request_record(payload)
    if prompt and record_tdd_prompt_authorization(
        payload, prompt, turn_key=turn_key
    ):
        return None

    tool_input_data = extract_tool_input(payload)
    if is_non_behavioral_tool_edit(
        path, tool_input_data, before_fallback=before
    ):
        return None
    if before and is_non_behavioral_edit(path, before, text):
        return None

    if stage == "red_pending_verification":
        if not is_scaffolding_only_text(text, path=path):
            return (
                "202_Test_Driven_Development.md § 202(a)(1). Red step "
                "scaffolding: writing business logic or control flow before "
                "owner green authorization is prohibited. Only stubs and "
                "type signatures are permitted."
            )
    elif stage == "red_verified":
        return (
            "202_Test_Driven_Development.md § 202(c). Gate transition: owner "
            "authorization is required before advancing into green step and "
            "modifying production code."
        )
    return None


def record_tdd_test_mutation(
    state: dict[str, Any], path: str, stage: str
) -> bool:
    """Record test file mutation and transition state to red_pending."""
    if stage != "green_authorized":
        state["tdd_stage"] = "red_pending_verification"
    mods = state.setdefault("tdd_modified_tests", [])
    if path and path not in mods:
        mods.append(path)
    state["tdd_lint_verified"] = False
    return True


def record_tdd_production_mutation(state: dict[str, Any], stage: str) -> bool:
    """Record production file mutation under green_authorized stage."""
    if stage != "green_authorized":
        return False
    state["tdd_prod_mutated_in_green"] = True
    state["tdd_tests_passed_in_green"] = False
    state["tdd_lint_verified"] = False
    return True


def record_tdd_mutation_tool(
    state: dict[str, Any], path: str, workspace_root: Path, stage: str
) -> bool:
    """Record file mutation from a mutating tool call."""
    if is_tdd_test_path(path):
        return record_tdd_test_mutation(state, path, stage)
    if is_tdd_production_path(path, workspace_root):
        return record_tdd_production_mutation(state, stage)
    return False


def _reconcile_green_completion(state: dict[str, Any]) -> None:
    """Transition green_authorized stage to idle when all checks pass."""
    if (
        state.get("tdd_prod_mutated_in_green")
        and state.get("tdd_tests_passed_in_green")
        and state.get("tdd_lint_verified")
    ):
        state["tdd_stage"] = "idle"
        state["tdd_modified_tests"] = []


def record_tdd_test_runner(
    state: dict[str, Any], stage: str, has_error: bool
) -> bool:
    """Record test runner result and update stage accordingly."""
    if stage in {"red_pending_verification", "red_verified", "green_verified"}:
        if has_error:
            state["tdd_stage"] = "red_verified"
        elif state.get("tdd_lint_verified"):
            state["tdd_stage"] = "idle"
            state["tdd_modified_tests"] = []
        else:
            state["tdd_stage"] = "green_verified"
        return True
    if stage == "green_authorized":
        state["tdd_tests_passed_in_green"] = not has_error
        if not has_error:
            _reconcile_green_completion(state)
        return True
    return False


def record_tdd_linter(
    state: dict[str, Any], stage: str, has_error: bool
) -> bool:
    """Record linter execution and advance idle stage when complete."""
    state["tdd_lint_verified"] = not has_error
    current_stage = str(state.get("tdd_stage") or stage)
    if not has_error:
        if current_stage == "green_authorized":
            _reconcile_green_completion(state)
        elif current_stage == "green_verified":
            state["tdd_stage"] = "idle"
            state["tdd_modified_tests"] = []
    return True


def parse_shell_command_segments(command: str) -> list[str]:
    """Split a compound shell command into individual trimmed segments."""
    if not command:
        return []
    parts = re.split(r"&&|\|\||;", command)
    return [part.strip() for part in parts if part.strip()]


def _inspect_failure_component(output_text: str) -> str:
    """Classify compound command failure into lint, test, or both."""
    if not output_text:
        return "both"
    has_test_fail = bool(
        re.search(
            r"\b\d+\s+failed\b|===+\s*FAILURES\s*===+|"
            r"AssertionError|ERROR\s+collecting|"
            r"---\s+FAIL:|^FAIL\t|"
            r"Test Files\s+\d+\s+failed|^\s*FAIL\s+\S+",
            output_text,
            re.MULTILINE,
        )
    )
    has_lint_fail = bool(
        re.search(
            r"Found \d+ error|\b[EWFD]\d{3,4}\s|"
            r"\b\d+\s+files?\s+would be reformatted|would reformat|"
            r"^#\s+\S+|\bvet:|error TS\d+|"
            r"\d+\s+errors?,\s+\d+\s+warnings?",
            output_text,
            re.MULTILINE,
        )
    )
    if has_lint_fail and not has_test_fail:
        return "lint_failed"
    if has_test_fail and not has_lint_fail:
        return "test_failed"
    return "both"


def _has_lint_before_test_in_and_chain(command: str) -> bool:
    """Return True when a pure && chain runs lint-only before tests."""
    if not command or re.search(r"\|\||;", command):
        return False
    segments = [seg.strip() for seg in command.split("&&") if seg.strip()]
    saw_lint = False
    for seg in segments:
        if COMPOSITE_VERIFY_CMD_RE.search(seg):
            return False
        is_lint = bool(LINTER_CMD_RE.search(seg))
        is_test = bool(TEST_RUNNER_CMD_RE.search(seg))
        if is_test:
            return saw_lint and not is_lint
        if is_lint:
            saw_lint = True
    return False


def _derive_tdd_command_flags(command: str) -> tuple[bool, bool]:
    """Return (has_test, has_lint) flags for segments of command."""
    segments = parse_shell_command_segments(command)
    has_composite = any(COMPOSITE_VERIFY_CMD_RE.search(s) for s in segments)
    has_test = has_composite or any(
        TEST_RUNNER_CMD_RE.search(s) for s in segments
    )
    has_lint = has_composite or any(LINTER_CMD_RE.search(s) for s in segments)
    return has_test, has_lint


def _record_compound_tdd_failure(
    state: dict[str, Any],
    stage: str,
    output_text: str,
    command: str = "",
) -> bool:
    """Record failure attribution for a compound test and linter command."""
    kind = _inspect_failure_component(output_text)
    if kind == "lint_failed":
        return record_tdd_linter(state, stage, True)
    if kind == "test_failed":
        changed = False
        if "All checks passed!" in output_text or (
            _has_lint_before_test_in_and_chain(command)
        ):
            changed = record_tdd_linter(state, stage, False)
        return record_tdd_test_runner(state, stage, True) or changed
    changed = record_tdd_test_runner(state, stage, True)
    return record_tdd_linter(state, stage, True) or changed


def record_tdd_command(
    state: dict[str, Any],
    command: str,
    has_error: bool,
    stage: str,
    *,
    output_text: str = "",
) -> bool:
    """Record test runner and linter commands from shell tool executions."""
    has_test, has_lint = _derive_tdd_command_flags(command)
    if not has_test and not has_lint:
        return False
    if has_error and has_test and has_lint:
        return _record_compound_tdd_failure(
            state, stage, output_text, command=command
        )

    changed = False
    if has_test:
        changed = record_tdd_test_runner(state, stage, has_error) or changed
    if has_lint:
        changed = record_tdd_linter(state, stage, has_error) or changed
    return changed


def _record_pending_command(
    state: dict[str, Any], payload: dict[str, Any], command: str, stage: str
) -> bool:
    """Store un-flushed TDD command metadata for post-tool reconciliation."""
    has_test, has_lint = _derive_tdd_command_flags(command)
    if not has_test and not has_lint:
        return False
    pending = list(state.get("tdd_pending_commands") or [])
    pending.append(
        {
            "command": command,
            "step_idx": payload.get("stepIdx"),
            "pre_stage": stage,
            "pre_tests_passed_in_green": bool(
                state.get("tdd_tests_passed_in_green")
            ),
            "pre_lint_verified": bool(state.get("tdd_lint_verified")),
        }
    )
    state["tdd_pending_commands"] = pending[-10:]
    return True


def _reconcile_pending_pre_stage(
    state: dict[str, Any],
    item: dict[str, Any],
    has_test: bool,
    has_lint: bool,
) -> str:
    """Restore affected optimistic flags from item and return eval stage."""
    pre_stage = str(item.get("pre_stage") or state.get("tdd_stage") or "idle")
    is_red = pre_stage in {
        "red_pending_verification",
        "red_verified",
        "green_verified",
    }
    is_green = pre_stage == "green_authorized" and bool(
        state.get("tdd_prod_mutated_in_green")
    )
    if not is_red and not is_green:
        return str(state.get("tdd_stage") or "idle")

    if has_lint:
        state["tdd_lint_verified"] = bool(item.get("pre_lint_verified"))
    if is_red:
        if has_test:
            state["tdd_stage"] = pre_stage
        return str(state.get("tdd_stage") or pre_stage)

    state["tdd_stage"] = "green_authorized"
    if has_test:
        state["tdd_tests_passed_in_green"] = bool(
            item.get("pre_tests_passed_in_green")
        )
    return "green_authorized"


def _record_pending_command_failure(
    state: dict[str, Any], item: dict[str, Any], cmd: str, output_text: str
) -> None:
    """Apply a reconciled failing TDD command against recorded pre-stage."""
    has_test, has_lint = _derive_tdd_command_flags(cmd)
    eval_stage = _reconcile_pending_pre_stage(state, item, has_test, has_lint)
    record_tdd_command(state, cmd, True, eval_stage, output_text=output_text)


def _reconcile_pending_item(
    state: dict[str, Any], item: Any, transcript_path: Any
) -> tuple[bool, bool]:
    """Reconcile one pending entry, returning (resolved, changed)."""
    if not isinstance(item, dict):
        return True, True
    cmd = str(item.get("command") or "")
    step_idx = item.get("step_idx")
    if not cmd or isinstance(step_idx, bool) or not isinstance(step_idx, int):
        return True, True
    probe = {
        "transcriptPath": transcript_path,
        "stepIdx": step_idx,
        "toolInput": {"CommandLine": cmd},
    }
    outcome, output_text = load_command_execution_outcome(probe)
    if outcome is None:
        return False, False
    if outcome:
        _record_pending_command_failure(state, item, cmd, output_text)
    return True, True


def reconcile_tdd_pending_commands(payload: dict[str, Any]) -> None:
    """Re-evaluate pending TDD commands once transcript/step outputs flush."""
    state = load_state(payload)
    pending = state.get("tdd_pending_commands")
    if not isinstance(pending, list) or not pending:
        return

    transcript_path = payload.get("transcriptPath") or payload.get(
        "transcript_path"
    )
    remaining: list[dict[str, Any]] = []
    changed = False
    for item in pending:
        resolved, item_changed = _reconcile_pending_item(
            state, item, transcript_path
        )
        changed = item_changed or changed
        if not resolved and isinstance(item, dict):
            remaining.append(item)

    if changed:
        state["tdd_pending_commands"] = remaining[-10:]
        persist_state(payload, state)


def _record_tdd_shell_post_tool(
    state: dict[str, Any], payload: dict[str, Any], command: str, stage: str
) -> bool:
    """Inspect shell tool outcome after execution and record TDD state."""
    payload_cmd = extract_command(extract_tool_input(payload))
    if payload_cmd and payload_cmd != command:
        return record_tdd_command(
            state,
            command,
            bool(payload.get("error")),
            stage,
            output_text="",
        )
    outcome, output_text = load_command_execution_outcome(payload)
    has_error = outcome if outcome is not None else bool(payload.get("error"))
    has_transcript = bool(
        payload.get("transcriptPath") or payload.get("transcript_path")
    )
    changed = False
    if outcome is None and not has_error and has_transcript:
        changed = _record_pending_command(state, payload, command, stage)
    return (
        record_tdd_command(
            state, command, has_error, stage, output_text=output_text
        )
        or changed
    )


def record_tdd_post_tool(
    payload: dict[str, Any], tool: str, path: str, command: str
) -> None:
    """Record test modifications, test runner executions, and linter runs."""
    state = load_state(payload)
    stage = state.get("tdd_stage", "idle")
    changed = False

    if tool in MUTATING_TOOLS:
        tool_input_data = extract_tool_input(payload)
        if not is_non_behavioral_tool_edit(
            path, tool_input_data, before_fallback=""
        ):
            workspace_root = resolve_workspace_root(payload)
            changed = (
                record_tdd_mutation_tool(state, path, workspace_root, stage)
                or changed
            )

    if command:
        changed = (
            _record_tdd_shell_post_tool(state, payload, command, stage)
            or changed
        )

    if changed:
        persist_state(payload, state)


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


def find_green_authorized_block_reason(
    state: dict[str, Any],
) -> str | None:
    """Return deny reason if green stage mutations lack test or lint proof."""
    mutated = state.get("tdd_prod_mutated_in_green")
    passed = state.get("tdd_tests_passed_in_green")
    linted = state.get("tdd_lint_verified")
    if mutated and not passed:
        return (
            "202_Test_Driven_Development.md § 202(e). Post-authorization "
            "verification: automated tests covering green implementation "
            "must be executed and pass."
        )
    if mutated and not linted:
        return (
            "202_Test_Driven_Development.md § 202(e). Post-authorization "
            "verification: applicable linters must pass on green changes."
        )
    return None


def find_tdd_stop_block_reason(payload: dict[str, Any]) -> str | None:
    """Return stop reason when turn concludes without meeting TDD checks."""
    reconcile_tdd_pending_commands(payload)
    state = load_state(payload)
    stage = state.get("tdd_stage", "idle")
    workspace_root = resolve_workspace_root(payload)

    if stage in {"red_pending_verification", "green_verified", "red_verified"}:
        mods = state.get("tdd_modified_tests", [])
        if mods and not any(is_git_dirty_path(p, workspace_root) for p in mods):
            state["tdd_stage"] = "idle"
            state["tdd_modified_tests"] = []
            state["tdd_pending_commands"] = []
            persist_state(payload, state)
            return None

    if stage == "red_pending_verification":
        return (
            "202_Test_Driven_Development.md § 202(b)(1). Modified tests must "
            "be executed to verify test execution results prior to ending turn."
        )
    if stage == "green_verified":
        if not state.get("tdd_lint_verified"):
            return (
                "202_Test_Driven_Development.md § 202(d). Pre-presentation "
                "lint: all applicable linters must pass on modified tests "
                "before concluding."
            )
        state["tdd_stage"] = "idle"
        state["tdd_modified_tests"] = []
        persist_state(payload, state)
        return None
    if stage == "red_verified" and not state.get("tdd_lint_verified"):
        return (
            "202_Test_Driven_Development.md § 202(d). Pre-presentation lint: "
            "all applicable linters must pass on modified tests before "
            "presentation."
        )
    if stage == "green_authorized":
        return find_green_authorized_block_reason(state)
    return None
