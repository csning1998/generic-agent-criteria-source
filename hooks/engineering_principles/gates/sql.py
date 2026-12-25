"""Guest SQL and file-level mutating SQL write guards."""

from __future__ import annotations

import re
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any

from engineering_principles.gates import RULE_RUNTIME_AND_SQL_SAFETY
from engineering_principles.gates import has_added_match
from engineering_principles.gates import render_cite
from engineering_principles.runtime.config import GUEST_SQL_CMD_RE
from engineering_principles.runtime.config import IAC_SQL_RE
from engineering_principles.runtime.config import MUTATING_SQL_RE
from engineering_principles.runtime.config import SQL_GRANT_REVOKE_RE
from engineering_principles.runtime.paths import is_iac_path
from engineering_principles.runtime.paths import normalize_posix


DOC_AND_DATA_SUFFIXES = frozenset(
    {
        ".md",
        ".markdown",
        ".mdx",
        ".rst",
        ".adoc",
        ".txt",
        ".json",
        ".jsonl",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",
        ".csv",
        ".tsv",
        ".svg",
        ".xml",
        ".html",
        ".htm",
        ".lock",
        ".sum",
        ".mod",
        ".hcl",
        ".env",
        ".envrc",
    }
)
SCRIPT_AND_SQL_SUFFIXES = frozenset(
    {
        ".sh",
        ".bash",
        ".zsh",
        ".ksh",
        ".fish",
        ".ps1",
        ".sql",
        ".mk",
    }
)
BUILD_AND_CI_NAMES = frozenset(
    {
        "makefile",
        "gnumakefile",
        "justfile",
        "jenkinsfile",
        "dockerfile",
        "containerfile",
        "taskfile.yml",
        "taskfile.yaml",
        "compose.yml",
        "compose.yaml",
    }
)
BUILD_AND_CI_PREFIXES = (
    "makefile.",
    "dockerfile.",
    "containerfile.",
    ".gitlab-ci.",
    "azure-pipelines.",
    "bitbucket-pipelines.",
    "docker-compose.",
)
EXECUTABLE_AND_CI_DIRS = frozenset(
    {
        "scripts",
        "script",
        "bin",
        ".githooks",
        ".circleci",
        ".buildkite",
        "ci",
        ".ci",
    }
)
CI_DIR_PAIRS = frozenset(
    {
        (".github", "workflows"),
        (".gitlab", "ci"),
    }
)


def _normalize_template_path(path: str) -> PurePosixPath:
    """Return POSIX path normalized without a trailing .j2 template suffix."""
    pure = PurePosixPath(normalize_posix(path))
    if pure.suffix.lower() == ".j2" and pure.stem:
        return pure.with_name(pure.stem)
    return pure


def is_sql_document_path(path: str) -> bool:
    """Return True when the path targets a SQL source or SQL template file."""
    return (
        bool(path) and _normalize_template_path(path).suffix.lower() == ".sql"
    )


def _has_shebang_header(path: str, text: str) -> bool:
    """Return True when new text or existing disk file starts with a shebang."""
    if text.lstrip("\ufeff").startswith("#!"):
        return True
    if not path:
        return False
    candidate = Path(path).expanduser()
    try:
        if candidate.is_file():
            with candidate.open("rb") as handle:
                head = handle.read(128)
            return head.lstrip(b"\xef\xbb\xbf").startswith(b"#!")
    except OSError:
        return False
    return False


def is_mutating_sql_file_target(path: str, text: str = "") -> bool:
    """Return True if path is an executable, build, CI, or SQL target."""
    if not path:
        return False
    pure = _normalize_template_path(path)
    parts_lower = [part.lower() for part in pure.parts]
    if ".git" in parts_lower:
        return False
    name = pure.name.lower()
    suffix = pure.suffix.lower()
    if suffix in DOC_AND_DATA_SUFFIXES or name.startswith(".env."):
        return False
    if suffix == "" and name in {"readme", "license", "changelog", "notice"}:
        return False
    if suffix in SCRIPT_AND_SQL_SUFFIXES:
        return True
    if name in BUILD_AND_CI_NAMES or name.startswith(BUILD_AND_CI_PREFIXES):
        return True
    parents = parts_lower[:-1]
    if any(part in EXECUTABLE_AND_CI_DIRS for part in parents):
        return True
    if any(
        (parents[idx], parents[idx + 1]) in CI_DIR_PAIRS
        for idx in range(len(parents) - 1)
    ):
        return True
    return suffix == "" and _has_shebang_header(path, text)


def _find_mutating_sql_pattern(text: str) -> re.Pattern[str] | None:
    """Return matching mutating SQL regex inside a confirmed SQL context."""
    if MUTATING_SQL_RE.search(text):
        return MUTATING_SQL_RE
    if SQL_GRANT_REVOKE_RE.search(text):
        return SQL_GRANT_REVOKE_RE
    return None


def find_guest_sql_command_reason(
    state: dict[str, Any], command: str
) -> str | None:
    """Return a deny reason for a mutating guest SQL shell command."""
    if not command or not GUEST_SQL_CMD_RE.search(command):
        return None
    pattern = _find_mutating_sql_pattern(command)
    if pattern is None:
        return None
    if state.get("guest_sql_leave"):
        return None
    return render_cite(
        RULE_RUNTIME_AND_SQL_SAFETY,
        command,
        pattern,
        "Mutating guest SQL is forbidden. Do not run ALTER USER, "
        "password reset, or other state changes to repair IaC drift. "
        "Read-only psql debug does not need leave. Owner phrase for a "
        "mutating guest command: allow guest sql.",
    )


_SQL_DOC_EXCEPTION_RE = re.compile(r"(forbid|MUST NOT|do not).{0,40}psql", re.I)


def _extract_sql_non_doc_lines(text: str) -> str:
    """Blank prose lines forbidding psql when they contain no SQL mutation."""
    kept: list[str] = []
    for line in text.splitlines():
        is_doc_only = bool(_SQL_DOC_EXCEPTION_RE.search(line)) and not bool(
            MUTATING_SQL_RE.search(line) or SQL_GRANT_REVOKE_RE.search(line)
        )
        kept.append("" if is_doc_only else line)
    return "\n".join(kept)


def find_iac_sql_reason(path: str, text: str, before: str) -> str | None:
    """Return a deny reason for IaC that embeds psql or postgresql."""
    if not is_iac_path(path):
        return None
    scoped_text = _extract_sql_non_doc_lines(text)
    scoped_before = _extract_sql_non_doc_lines(before) if before else ""
    if not has_added_match(scoped_before, scoped_text, IAC_SQL_RE):
        return None
    return render_cite(
        RULE_RUNTIME_AND_SQL_SAFETY,
        scoped_text,
        IAC_SQL_RE,
        "terraform, ansible, and packer files must not invoke psql, "
        "ALTER USER, or community.postgresql to patch guest state.",
    )


def _extract_sql_code_from_line(line: str, in_block: bool) -> tuple[str, bool]:
    """Strip SQL block comment spans from one line, keeping code outside."""
    rest = line
    if in_block:
        end = rest.find("*/")
        if end == -1:
            return "", True
        rest = rest[end + 2 :]
    rest = re.sub(r"/\*.*?\*/", " ", rest)
    if rest.lstrip().startswith("--"):
        return "", False
    open_idx = rest.find("/*")
    if open_idx != -1:
        return rest[:open_idx], True
    return rest, False


def _extract_sql_non_comment_lines(text: str) -> str:
    """Keep executable SQL lines and blank out -- and /* ... */ comments."""
    filtered: list[str] = []
    in_block = False
    for line in text.splitlines():
        kept, in_block = _extract_sql_code_from_line(line, in_block)
        filtered.append(kept)
    return "\n".join(filtered)


def _extract_non_comment_lines(path: str, text: str) -> str:
    """Keep executable lines and blank out comments to preserve indices."""
    if is_sql_document_path(path):
        return _extract_sql_non_comment_lines(text)
    return "\n".join(
        "" if line.lstrip().startswith("#") else line
        for line in text.splitlines()
    )


def _extract_psql_lines(text: str) -> str:
    """Keep only psql invocation lines, blanking others for line alignment."""
    return "\n".join(
        line if re.search(r"\bpsql\b", line, re.I) else ""
        for line in text.splitlines()
    )


def find_mutating_sql_file_reason(
    path: str, text: str, before: str
) -> str | None:
    """Return a deny reason for a non-IaC file that embeds mutating SQL."""
    if is_iac_path(path) or not is_mutating_sql_file_target(path, text):
        return None
    masked_text = _extract_sql_non_doc_lines(
        _extract_non_comment_lines(path, text)
    )
    masked_before = (
        _extract_sql_non_doc_lines(_extract_non_comment_lines(path, before))
        if before
        else ""
    )
    cite_text = masked_text
    pattern: re.Pattern[str] | None = None
    if has_added_match(masked_before, masked_text, MUTATING_SQL_RE):
        pattern = MUTATING_SQL_RE
    elif is_sql_document_path(path):
        if has_added_match(masked_before, masked_text, SQL_GRANT_REVOKE_RE):
            pattern = SQL_GRANT_REVOKE_RE
    else:
        psql_text = _extract_psql_lines(masked_text)
        psql_before = _extract_psql_lines(masked_before)
        if has_added_match(psql_before, psql_text, SQL_GRANT_REVOKE_RE):
            pattern = SQL_GRANT_REVOKE_RE
            cite_text = psql_text
    if pattern is None:
        return None
    return render_cite(
        RULE_RUNTIME_AND_SQL_SAFETY,
        cite_text,
        pattern,
        "A script, Makefile, or CI file must not invoke ALTER USER or "
        "other mutating SQL to patch declaration drift.",
    )
