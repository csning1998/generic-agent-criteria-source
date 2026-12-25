"""Repository hygiene gates for criteria markdown, skills, and complexity."""

from __future__ import annotations

import ast
import re
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parent.parent
_CRITERIA_DIR = _REPO_ROOT / "hooks" / "criteria"
_HOOKS_DIR = _REPO_ROOT / "hooks"
_SKILLS_DIR = _REPO_ROOT / "skills"
_PYTHON_SOURCE_ROOTS = (_HOOKS_DIR, _SKILLS_DIR)
_SKILL_ROOTS = (
    _SKILLS_DIR,
    _REPO_ROOT / "hooks" / "adapters" / "skills",
)
_FRONTMATTER_NAME_RE = re.compile(r"^name:\s*(\S+)\s*$", re.MULTILINE)
_SELF_REF_RE = re.compile(
    r"invokes it by name\s*\(\s*`([^`]+)`\s*\)", re.IGNORECASE
)
_MAX_COMPLEXITY = 15
_MAX_FILE_LINES = 350
_LEGACY_COMPLEXITY_ALLOWLIST: dict[str, int] = {}
_COGNITIVE_BRANCH_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.IfExp,
)


def _iter_non_fenced_lines(text: str) -> list[tuple[int, str]]:
    """Return (lineno, stripped_line) pairs outside fenced code blocks."""
    in_fence = False
    result: list[tuple[int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if not in_fence:
            result.append((lineno, stripped))
    return result


def _find_consecutive_duplicates(path: Path) -> list[str]:
    """Return duplicate consecutive non-empty lines in a markdown file."""
    hits: list[str] = []
    prev_text = ""
    for lineno, stripped in _iter_non_fenced_lines(
        path.read_text(encoding="utf-8")
    ):
        if not stripped:
            prev_text = ""
            continue
        if stripped == prev_text:
            rel = path.relative_to(_REPO_ROOT)
            hits.append(f"{rel}:{lineno}: {stripped[:60]}")
        prev_text = stripped
    return hits


def _extract_frontmatter_name(text: str) -> str | None:
    """Extract the YAML frontmatter name field from a SKILL.md document."""
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end == -1:
        return None
    match = _FRONTMATTER_NAME_RE.search(text[4:end])
    return match.group(1) if match else None


def _compute_node_complexity(
    node: ast.AST, nesting: int, func_name: str
) -> int:
    """Compute approximate SonarQube cognitive complexity for an AST node."""
    score = 0
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(child, ast.BoolOp):
            score += 1
            score += _compute_node_complexity(child, nesting, func_name)
            continue
        if isinstance(child, _COGNITIVE_BRANCH_NODES):
            score += 1 + nesting
            score += _compute_node_complexity(child, nesting + 1, func_name)
            continue
        if isinstance(child, (ast.Break, ast.Continue)):
            score += 1
            continue
        if (
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == func_name
        ):
            score += 1
        score += _compute_node_complexity(child, nesting, func_name)
    return score


def _find_complex_functions(path: Path) -> list[str]:
    """Return functions in path exceeding the complexity limit or baseline."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    offenders: list[str] = []
    rel = path.relative_to(_REPO_ROOT).as_posix()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        score = _compute_node_complexity(node, 0, node.name)
        key = f"{rel}:{node.name}"
        limit = _LEGACY_COMPLEXITY_ALLOWLIST.get(key, _MAX_COMPLEXITY)
        if score > limit:
            offenders.append(f"{key}:{node.lineno} ({score} > {limit})")
    return offenders


def test_criteria_markdown_has_no_consecutive_duplicate_lines() -> None:
    """Reject verbatim duplicate consecutive lines in criteria specs."""
    duplicates: list[str] = []
    for md_path in sorted(_CRITERIA_DIR.rglob("*.md")):
        duplicates.extend(_find_consecutive_duplicates(md_path))
    assert duplicates == []


def test_skill_frontmatter_and_self_references_match() -> None:
    """Verify SKILL.md directory, frontmatter name, and self-references."""
    mismatches: list[str] = []
    for root in _SKILL_ROOTS:
        if not root.is_dir():
            continue
        for skill_md in sorted(root.glob("*/SKILL.md")):
            text = skill_md.read_text(encoding="utf-8")
            dir_name = skill_md.parent.name
            declared = _extract_frontmatter_name(text)
            rel = skill_md.relative_to(_REPO_ROOT)
            if declared != dir_name:
                mismatches.append(f"{rel}: name={declared!r} dir={dir_name!r}")
                continue
            for match in _SELF_REF_RE.finditer(text):
                if match.group(1) != declared:
                    mismatches.append(
                        f"{rel}: self-ref={match.group(1)!r} "
                        f"expected={declared!r}"
                    )
    assert mismatches == []


def test_hooks_python_cognitive_complexity_within_limit() -> None:
    """Verify every function under hooks/ stays at or below complexity 15."""
    offenders: list[str] = []
    for py_path in sorted(_HOOKS_DIR.rglob("*.py")):
        offenders.extend(_find_complex_functions(py_path))
    assert offenders == []


def test_skills_python_cognitive_complexity_within_limit() -> None:
    """Verify every function under skills/ stays at or below complexity 15."""
    offenders: list[str] = []
    for py_path in sorted(_SKILLS_DIR.rglob("*.py")):
        offenders.extend(_find_complex_functions(py_path))
    assert offenders == []


def test_python_source_file_length_within_limit() -> None:
    """Verify Python files under hooks/ and skills/ stay within 350 lines."""
    offenders: list[str] = []
    for root in _PYTHON_SOURCE_ROOTS:
        for py_path in sorted(root.rglob("*.py")):
            line_count = len(py_path.read_text(encoding="utf-8").splitlines())
            if line_count > _MAX_FILE_LINES:
                rel = py_path.relative_to(_REPO_ROOT).as_posix()
                offenders.append(f"{rel} ({line_count} > {_MAX_FILE_LINES})")
    assert offenders == []
