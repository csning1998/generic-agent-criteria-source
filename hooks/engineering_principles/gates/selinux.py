"""SELinux and container runtime PreToolUse gate (Sub-doc 61)."""

from __future__ import annotations

import re
import shlex
from pathlib import PurePosixPath


GOVERNED_BASENAMES = frozenset(
    {
        "compose.yml",
        "compose.yaml",
        "Containerfile",
        "Dockerfile",
    }
)

RELABEL_MOUNT_RE = re.compile(
    r"(?:(?:-v|--volume)(?:=|\s+)[\"']?[^\s:]+:[^\s:]+:"
    r"(?:[^\s\"']*?,)?[zZ](?:,[^\s\"']*)?[\"']?(?:\s|$|[\"']))"
    r"|(?:^\s*-\s*[\"']?[^\s:]+:[^\s:]+:"
    r"(?:[^\s\"']*?,)?[zZ](?:,[^\s\"']*)?[\"']?\s*(?:#.*)?$)"
    r"|(?:^\s*Volume\s*=\s*[\"']?[^\s:]+:[^\s:]+:"
    r"(?:[^\s\"']*?,)?[zZ](?:,[^\s\"']*)?[\"']?\s*(?:#.*)?$)"
    r"|\brelabel=",
    re.MULTILINE,
)

SELINUX_WRITE_CMD_RE = re.compile(
    r"(?:^\s*|[;&|(`{]\s*|\b(?:then|do|else)\s+"
    r"|\b(?:ba|z|da)?sh\s+(?:-\S+\s+)*[\"']\s*"
    r"|\b(?:sudo|doas|unshare|exec|xargs|env|nohup)\s+"
    r"(?:-\S+\s+)*)(?:\S*/)?"
    r"(?:chcon|restorecon|setfiles|chcat|semanage|setsebool|semodule)\b",
    re.MULTILINE,
)

SELINUX_BYPASS_OPT_RE = re.compile(
    r"""--security-opt(?:=|\s+)["']?(?:label[=:]disable|\S*\bspc_t)\b"""
    r"|\blabel:(?:disable|type:spc_t)\b"
    r"|\bSecurityLabelDisable\s*=\s*true\b"
    r"|\bSecurityLabelType\s*=\s*spc_t\b",
    re.IGNORECASE,
)

CONTAINER_CLI_RE = re.compile(r"\b(?:podman|docker)\b")
HOST_VOLUME_RE = re.compile(
    r"""(?:^|\s)(?:-v|--volume)(?:=|\s+)["']?([/.~$][^\s:]*):"""
)
BIND_MOUNT_RE = re.compile(r"""(?:^|\s)--mount(?:=|\s+)["']?\S*\btype=bind\b""")


def is_selinux_governed_file(path: str) -> bool:
    """Return True when path is a host hook or container declaration file."""
    if not path:
        return False
    posix = path.replace("\\", "/")
    parts = PurePosixPath(posix).parts
    if "tests" in parts or posix.endswith(".md"):
        return False
    if ".githooks" in parts:
        return True
    name = PurePosixPath(posix).name
    return name in GOVERNED_BASENAMES or name.endswith(".container")


def has_selinux_relabel_mount(text: str) -> bool:
    """Return True when text declares :z, :Z, or relabel= on a mount."""
    if not text:
        return False
    return bool(RELABEL_MOUNT_RE.search(text))


def has_selinux_state_write(text: str) -> bool:
    """Return True when text mutates SELinux labels/policy or uses spc_t."""
    if not text:
        return False
    return bool(
        SELINUX_WRITE_CMD_RE.search(text) or SELINUX_BYPASS_OPT_RE.search(text)
    )


def has_agent_host_bind_mount(command_text: str) -> bool:
    """Return True when a container command bind mounts a host path."""
    if not command_text or not CONTAINER_CLI_RE.search(command_text):
        return False
    return bool(
        HOST_VOLUME_RE.search(command_text)
        or BIND_MOUNT_RE.search(command_text)
    )


SEARCH_BINARIES = frozenset({"grep", "egrep", "fgrep", "rg"})
SELINUX_READONLY_FLAGS = frozenset({"-l", "--list-modules"})
SUBSTITUTION_MARKERS = ("$(", "`", "<(", ">(")


def _compute_separator_width(command_text: str, idx: int) -> int:
    """Return separator width (2 for &&/||/|&, 1 for ;/|/&/newline, else 0)."""
    if command_text[idx : idx + 2] in {"&&", "||", "|&"}:
        return 2
    if command_text[idx] in {";", "|", "\n"}:
        return 1
    if command_text[idx] == "&":
        prev_ch = command_text[idx - 1] if idx > 0 else ""
        next_ch = command_text[idx + 1] if idx + 1 < len(command_text) else ""
        if prev_ch not in {">", "<"} and next_ch != ">":
            return 1
    return 0


def _derive_quoted_step(
    command_text: str, idx: int, quote: str, buf: list[str]
) -> tuple[int, str]:
    """Consume one quoted step, returning the next index and active quote."""
    ch = command_text[idx]
    buf.append(ch)
    if ch == "\\" and quote == '"' and idx + 1 < len(command_text):
        buf.append(command_text[idx + 1])
        return idx + 2, quote
    next_quote = "" if ch == quote else quote
    return idx + 1, next_quote


def _record_segment(buf: list[str], segments: list[str]) -> None:
    """Append stripped buffer contents to segments if non-empty and clear."""
    segment = "".join(buf).strip()
    if segment:
        segments.append(segment)
    buf.clear()


def _parse_shell_segments(command_text: str) -> list[str]:
    """Split shell text on unquoted separators while preserving quotes."""
    segments: list[str] = []
    buf: list[str] = []
    quote = ""
    idx = 0
    length = len(command_text)
    while idx < length:
        if quote:
            idx, quote = _derive_quoted_step(command_text, idx, quote, buf)
            continue
        ch = command_text[idx]
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            idx += 1
            continue
        if ch == "\\" and idx + 1 < length:
            buf.append(command_text[idx : idx + 2])
            idx += 2
            continue
        sep_width = _compute_separator_width(command_text, idx)
        if sep_width:
            _record_segment(buf, segments)
            idx += sep_width
            continue
        buf.append(ch)
        idx += 1
    _record_segment(buf, segments)
    return segments


def _parse_segment_tokens(segment: str) -> list[str]:
    """Split a shell segment into tokens, falling back on malformed quotes."""
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def _is_git_grep_tokens(tokens: list[str]) -> bool:
    """Return True when tokens invoke git grep (allowing leading -C/-c)."""
    if not tokens or PurePosixPath(tokens[0]).name != "git":
        return False
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in {"-C", "-c", "--git-dir", "--work-tree"}:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        return tok == "grep"
    return False


def _has_shell_substitution(segment: str) -> bool:
    """Return True when segment contains command or process substitution."""
    return any(marker in segment for marker in SUBSTITUTION_MARKERS)


def _is_readonly_search_segment(segment: str) -> bool:
    """Return True for pure grep/rg/git-grep segments without substitution."""
    if _has_shell_substitution(segment):
        return False
    tokens = _parse_segment_tokens(segment)
    if not tokens:
        return False
    cmd = PurePosixPath(tokens[0]).name
    return cmd in SEARCH_BINARIES or _is_git_grep_tokens(tokens)


def _is_readonly_semodule_segment(segment: str) -> bool:
    """Return True when a segment only lists SELinux modules read-only."""
    if _has_shell_substitution(segment):
        return False
    tokens = _parse_segment_tokens(segment)
    if tokens and PurePosixPath(tokens[0]).name in {"sudo", "doas"}:
        tokens = tokens[1:]
    if len(tokens) < 2 or PurePosixPath(tokens[0]).name != "semodule":
        return False
    args = tokens[1:]
    return all(
        arg in SELINUX_READONLY_FLAGS or arg.startswith("--list-modules=")
        for arg in args
    )


def _derive_inspectable_segments(command_text: str) -> str:
    """Return command segments excluding pure searches and semodule -l."""
    kept: list[str] = []
    for segment in _parse_shell_segments(command_text):
        if _is_readonly_search_segment(segment):
            continue
        if _is_readonly_semodule_segment(segment):
            continue
        kept.append(segment)
    return "\n".join(kept)


def _find_command_deny_reason(command_text: str) -> str | None:
    """Return deny reason if an agent command violates Sub-doc 61."""
    if not command_text:
        return None
    scannable = _derive_inspectable_segments(command_text)
    if not scannable:
        return None
    if has_selinux_relabel_mount(scannable):
        return (
            "61-container-runtime-and-selinux.md § 4.3: SELinux relabel "
            "options (:z, :Z, relabel=) are prohibited on container mounts."
        )
    if has_selinux_state_write(scannable):
        return (
            "61-container-runtime-and-selinux.md § 4.7: SELinux label "
            "writes, policy changes, label=disable, and spc_t are "
            "prohibited. Report needed fcontext/restorecon to the owner."
        )
    if has_agent_host_bind_mount(scannable):
        return (
            "61-container-runtime-and-selinux.md § 4.6: agent commands "
            "MUST NOT bind mount host paths into containers via -v, "
            "--volume, or --mount type=bind."
        )
    return None


def _find_file_deny_reason(path: str, text: str) -> str | None:
    """Return deny reason if a governed file write violates Sub-doc 61."""
    if not (path and text and is_selinux_governed_file(path)):
        return None
    if has_selinux_relabel_mount(text):
        return (
            "61-container-runtime-and-selinux.md § 4.3: SELinux relabel "
            f"options (:z, :Z, relabel=) are prohibited in '{path}'."
        )
    if has_selinux_state_write(text):
        return (
            "61-container-runtime-and-selinux.md § 4.7: SELinux label "
            f"writes, label=disable, and spc_t are prohibited in '{path}'."
        )
    return None


def find_selinux_deny_reason(
    path: str, text: str, command_text: str
) -> str | None:
    """Return deny reason if command or governed file violates Sub-doc 61."""
    return _find_command_deny_reason(command_text) or _find_file_deny_reason(
        path, text
    )
