"""Token-level shell segment guards for Claude and Cursor PreToolUse."""

from __future__ import annotations

import shlex


SHELL_SEPARATORS = frozenset({"&&", "||", ";", "|", "&"})
LINE_CONTINUATION = "\\\n"
COMMIT_VALUE_FLAGS = frozenset("mFcCt")


def parse_shell_tokens(line: str) -> list[str]:
    """Split one shell line, with operators as tokens of their own."""
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return line.split()


def inspect_short_flag_cluster(token: str) -> tuple[bool, bool]:
    """Return whether a flag cluster contains -n and takes the next token."""
    for index, flag in enumerate(token[1:]):
        if flag == "n":
            return True, False
        if flag in COMMIT_VALUE_FLAGS:
            return False, index == len(token) - 2
    return False, False


def _is_short_flag(token: str) -> bool:
    """Return True when token is a single-dash short option cluster."""
    return token.startswith("-") and not token.startswith("--")


def extract_shell_segments(command: str) -> list[list[str]]:
    """Split shell command lines into unquoted token segments."""
    joined = command.replace(LINE_CONTINUATION, " ")
    segments: list[list[str]] = []
    for line in joined.splitlines():
        current: list[str] = []
        for token in parse_shell_tokens(line):
            if token in SHELL_SEPARATORS:
                if current:
                    segments.append(current)
                    current = []
                continue
            current.append(token)
        if current:
            segments.append(current)
    return segments


def _extract_segment_volume_specs(segment: list[str]) -> list[str]:
    """Extract unquoted -v / --volume values from one command segment."""
    specs: list[str] = []
    idx = 0
    while idx < len(segment):
        tok = segment[idx]
        if tok in ("-v", "--volume") and idx + 1 < len(segment):
            specs.append(segment[idx + 1])
            idx += 2
            continue
        if tok.startswith(("--volume=", "-v=")):
            specs.append(tok.split("=", 1)[1])
        elif tok.startswith("-v") and len(tok) > 2:
            specs.append(tok[2:])
        idx += 1
    return specs


def extract_volume_specs(command: str) -> list[str]:
    """Extract unquoted -v / --volume specifications from shell tokens."""
    specs: list[str] = []
    for segment in extract_shell_segments(command):
        specs.extend(_extract_segment_volume_specs(segment))
    return specs


def _has_segment_no_verify(segment: list[str]) -> bool:
    """Return True when one git segment passes an unquoted --no-ve* flag."""
    if not segment or segment[0].rsplit("/", 1)[-1] != "git":
        return False
    skip = False
    for tok in segment[1:]:
        if skip:
            skip = False
            continue
        if tok == "--":
            return False
        if tok.startswith("--no-ve"):
            return True
        if _is_short_flag(tok):
            _, skip = inspect_short_flag_cluster(tok)
    return False


def has_token_no_verify(command: str) -> bool:
    """Return True when any git segment passes an unquoted --no-ve* flag."""
    return any(
        _has_segment_no_verify(seg) for seg in extract_shell_segments(command)
    )


def _has_force_push_args(args: list[str]) -> bool:
    """Return True when push args contain --force or a short -f flag."""
    for tok in args:
        if tok == "--":
            return False
        if tok == "--force":
            return True
        if _is_short_flag(tok) and "f" in tok[1:]:
            return True
    return False


def _has_rm_rf_args(args: list[str]) -> bool:
    """Return True when rm args combine recursive and force flags."""
    has_r = has_f = False
    for tok in args:
        if tok == "--":
            break
        if _is_short_flag(tok):
            has_r = has_r or ("r" in tok[1:]) or ("R" in tok[1:])
            has_f = has_f or ("f" in tok[1:])
        else:
            has_r = has_r or tok == "--recursive"
            has_f = has_f or tok == "--force"
    return has_r and has_f


def has_destructive_push_or_rm(command: str) -> bool:
    """Return True for reordered git push --force/-f or rm -r -f variants."""
    for segment in extract_shell_segments(command):
        if not segment:
            continue
        head = segment[0].rsplit("/", 1)[-1]
        if head == "git" and "push" in segment[1:]:
            if _has_force_push_args(segment[segment.index("push") + 1 :]):
                return True
        elif head == "rm" and _has_rm_rf_args(segment[1:]):
            return True
    return False


def is_readonly_external_command(
    command: str,
    prefixes: list[str],
    readonly_globs: list[str],
    write_globs: list[str],
) -> bool:
    """Return True only when every external-write segment is read-only."""
    segments = extract_shell_segments(command)
    if not segments:
        return False
    for segment in segments:
        normalized = " ".join(segment)
        if not any(prefix in normalized for prefix in prefixes):
            continue
        if any(pat in normalized for pat in write_globs):
            return False
        if not any(pat in normalized for pat in readonly_globs):
            return False
    return True
