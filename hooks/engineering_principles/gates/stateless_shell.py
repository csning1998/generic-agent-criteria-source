"""Shell write target and payload extraction helpers for skill modules."""

from __future__ import annotations

import re


WRITE_TARGET_RE = re.compile(
    r"(?:>>?|tee(?:\s+-a)?)\s+"
    r"(?:'([^']+)'|\"([^\"]+)\"|([^\s;|&]+))"
)
# The scan runs in linear time because the body excludes the redirect and
# pipe characters. Callers strip the whitespace.
ECHO_RE = re.compile(r"^\s*echo(?:\s+-[neE]+)*\s(?P<body>[^>|]*)(?:>>?|\|)")
PRINTF_RE = re.compile(r"^\s*printf\s(?P<body>[^>|]*)(?:>>?|\|)")
HEREDOC_RE = re.compile(
    r"<<-?(['\"]?)(\w+)\1\n(.*?)\n\2(?:\n|$)",
    re.DOTALL,
)
PATH_TOKEN_RE = re.compile(r"'([^']*)'|\"([^\"]*)\"|([^\s;|&]+)")
SEGMENT_SPLIT_RE = re.compile(r"&&|\|\||[\n;]")


def is_skill_module_path(path: str) -> bool:
    """Return True when the path is under a skill-module directory."""
    posix = path.replace("\\", "/")
    return "/skill-module-" in posix or posix.startswith("skill-module-")


def _extract_path_token(match: re.Match[str]) -> str:
    """Return the captured path token from a PATH_TOKEN_RE match."""
    return match.group(1) or match.group(2) or match.group(3) or ""


def _extract_tokens(text: str) -> list[str]:
    """Return quoted or bare tokens from a shell fragment."""
    return [
        _extract_path_token(match)
        for match in PATH_TOKEN_RE.finditer(text or "")
    ]


def _has_sed_in_place(body: str) -> bool:
    """Return True when sed tokens include an -i flag."""
    return any(
        item == "-i" or item.startswith("-i") for item in _extract_tokens(body)
    )


def _extract_shell_segments(command: str) -> list[str]:
    """Split a command on &&, ||, semicolons, and newlines."""
    return [
        part.strip()
        for part in SEGMENT_SPLIT_RE.split(command or "")
        if part.strip()
    ]


def _extract_positional_args(tokens: list[str]) -> list[str]:
    """Return tokens after the command name, skipping short options."""
    return [item for item in tokens[1:] if not item.startswith("-")]


def extract_heredoc_bodies(command: str) -> list[str]:
    """Return heredoc bodies from a shell command."""
    return [match.group(3) for match in HEREDOC_RE.finditer(command or "")]


def _extract_regex_body(pattern: re.Pattern[str], segment: str) -> list[str]:
    """Return stripped body group when pattern matches a shell segment."""
    match = pattern.search(segment)
    if not match:
        return []
    body = match.group("body").strip()
    return [body] if body else []


def _extract_segment_write_payloads(segment: str) -> list[str]:
    """Return prospective written text extracted from one shell segment."""
    tokens = _extract_tokens(segment)
    if not tokens:
        return []
    head = tokens[0]
    if head == "echo":
        return _extract_regex_body(ECHO_RE, segment)
    if head == "printf":
        return _extract_regex_body(PRINTF_RE, segment)
    if head == "sed" and _has_sed_in_place(segment):
        args = _extract_positional_args(tokens)
        return args[:-1] if len(args) >= 2 else []
    return []


def extract_shell_write_payloads(command: str) -> list[str]:
    """Return text a shell write would put on disk."""
    blobs = extract_heredoc_bodies(command)
    for segment in _extract_shell_segments(command):
        blobs.extend(_extract_segment_write_payloads(segment))
    return blobs


def _extract_redirect_targets(command: str) -> list[str]:
    """Return raw targets following shell redirection or tee operators."""
    return [
        match.group(1) or match.group(2) or match.group(3) or ""
        for match in WRITE_TARGET_RE.finditer(command or "")
    ]


def _extract_command_dest_targets(segment: str) -> str | None:
    """Return destination argument for cp, mv, or in-place sed segments."""
    tokens = _extract_tokens(segment)
    if not tokens:
        return None
    head = tokens[0]
    args = _extract_positional_args(tokens)
    if not args:
        return None
    if head in {"cp", "mv"} or (head == "sed" and _has_sed_in_place(segment)):
        return args[-1]
    return None


def extract_shell_write_targets(command: str) -> list[str]:
    """Return skill-module destinations of redirect, tee, cp, mv, or sed -i."""
    raws = _extract_redirect_targets(command)
    for segment in _extract_shell_segments(command):
        dest = _extract_command_dest_targets(segment)
        if dest:
            raws.append(dest)
    found: list[str] = []
    for raw in raws:
        if raw and is_skill_module_path(raw) and raw not in found:
            found.append(raw)
    return found
