"""Pure shell, SELinux, and git-hook-bypass guard checks for PreToolUse."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from shell_guards import COMMIT_VALUE_FLAGS
from shell_guards import LINE_CONTINUATION
from shell_guards import SHELL_SEPARATORS
from shell_guards import extract_volume_specs
from shell_guards import has_destructive_push_or_rm
from shell_guards import has_token_no_verify
from shell_guards import inspect_short_flag_cluster
from shell_guards import is_readonly_external_command
from shell_guards import parse_shell_tokens


__all__ = [
    "COMMIT_VALUE_FLAGS",
    "CURSOR_MCP_WRITE_MARKERS",
    "HARD_DENY_COMMAND_SUBSTRINGS",
    "HOST_BIND_MOUNT_REASON",
    "LINE_CONTINUATION",
    "SHELL_SEPARATORS",
    "TEMP_DIRECTORIES",
    "find_shell_ban_reason",
    "has_commit_no_verify_flag",
    "has_git_hook_bypass",
    "has_host_bind_mount",
    "has_line_commit_no_verify_flag",
    "has_selinux_relabel_mount",
    "has_selinux_state_write",
    "inspect_short_flag_cluster",
    "is_readonly_external_command",
    "is_temp_path",
    "is_tool_name_marker",
    "parse_shell_tokens",
]


HARD_DENY_COMMAND_SUBSTRINGS = ("git push --force", "git push -f", "rm -rf")
# A relabel rewrites the label of the whole source tree and thereby revokes
# access from every container which mounts a path below the source (Sub-doc 61).
VOLUME_FLAG = r"""(?:^|\s)(?:-v(?:=|\s+)?|--volume(?:=|\s+))["']?"""
VOLUME_OPTIONS_PATTERN = re.compile(
    VOLUME_FLAG + r"""[^\s"':]*:[^\s"':]+:([^\s"']+)"""
)
MOUNT_RELABEL_PATTERN = re.compile(r"(?:^|\s)--mount(?:=|\s+)\S*\brelabel=")
RELABEL_VOLUME_OPTIONS = frozenset({"z", "Z"})
# A bind mount exposes a host label to the container label, which SELinux
# denies on an MCS mismatch and which tempts a relabel (Sub-doc 61).
CONTAINER_CLI_PATTERN = re.compile(r"\b(?:podman|docker|nerdctl|buildah)\b")
VOLUME_SOURCE_PATTERN = re.compile(VOLUME_FLAG + r"""([^\s"':]+):""")
BIND_MOUNT_PATTERN = re.compile(
    r"""(?:^|\s)--mount(?:=|\s+)["']?\S*\btype=bind\b"""
)
# kube play and compose read mounts from a file which the gate cannot inspect.
DECLARED_MOUNT_PATTERN = re.compile(
    r"\b(?:podman|docker)\s+(?:kube\s+play|play\s+kube|compose)\b"
    r"|\b(?:podman|docker)-compose\b"
)
# A label write, a policy change, or label=disable alters SELinux state on
# the owner host, which only the owner decides (Sub-doc 61).
SELINUX_WRITE_PATTERN = re.compile(
    r"(?:^\s*|[;&|(`{]\s*|\b(?:then|do|else)\s+"
    r"|\b(?:ba|z|da)?sh\s+(?:-\S+\s+)*[\"']\s*"
    r"|\b(?:sudo|doas|unshare|exec|xargs|env|nohup)\s+"
    r"(?:-\S+\s+)*)(?:\S*/)?"
    r"(?:chcon|restorecon|setfiles|chcat|semanage|setsebool|semodule)\b",
    re.MULTILINE,
)
LABEL_DISABLE_PATTERN = re.compile(
    r"""--security-opt(?:=|\s+)["']?(?:label[=:]disable|\S*\bspc_t)\b"""
)
HOST_PATH_PREFIXES = ("/", ".", "~", "$")
# The hook compares paths with these roots and never writes there.
# /tmp remains listed because TMPDIR may sit below /tmp.
TEMP_DIRECTORIES = (
    Path(tempfile.gettempdir()),
    Path("/tmp"),  # NOSONAR
    Path("/var/tmp"),  # NOSONAR
)
# Git treats config keys as case-insensitive, and every spelling counts.
HOOKS_PATH_OVERRIDE_PATTERN = re.compile(
    r"-c\s*[\"']?core\.hooksPath="
    r"|GIT_CONFIG_[A-Z0-9_]*=[^\n]*core\.hooksPath"
    r"|\bconfig\b(?:(?!--get)[^\n;&|])*\bcore\.hooksPath\b",
    re.IGNORECASE,
)
# A quoted separator and an abbreviation of --no-verify still reach git.
# An extra match is the safe direction for a deny gate.
NO_VERIFY_PATTERN = re.compile(r"\bgit\b[^\n]*\s--no-ve(?:rify|rif|ri|r)?\b")
COMMIT_TREE_PATTERN = re.compile(r"\bgit\b[^\n]*\bcommit-tree\b")
CURSOR_MCP_WRITE_MARKERS = (
    "save_note",
    "save_merge_request_review",
    "save_merge_request",
    "create_issue",
    "create_pull_request",
    "add_issue_comment",
    "add_comment_to_pending_review",
    "pull_request_review_write",
    "issue_write",
    "merge_pull_request",
    "accept_merge_request",
)

HOST_BIND_MOUNT_REASON = (
    "61-container-runtime-and-selinux.md: a host bind mount into a "
    "container, including a mount declared through kube play or compose, "
    "is prohibited in agent commands and agent-written scripts. "
    "Copy files into the container with podman create and podman cp."
)


def _is_marker_left_boundary(lowered: str, idx: int) -> bool:
    """Return True when the character before idx starts a tool-id token."""
    if idx == 0:
        return True
    prev = lowered[idx - 1]
    if prev in "-:." or prev.isspace():
        return True
    if prev == "_" and idx >= 2 and lowered[idx - 2] == "_":
        return True
    return not (prev.isalnum() or prev == "_")


def is_tool_name_marker(lowered: str, marker: str) -> bool:
    """True when marker is a tool-id token, not a prefix of a longer token."""
    if not marker:
        return False
    start = 0
    while (idx := lowered.find(marker, start)) != -1:
        end = idx + len(marker)
        has_right_word = end < len(lowered) and (
            lowered[end].isalnum() or lowered[end] == "_"
        )
        if not has_right_word and _is_marker_left_boundary(lowered, idx):
            return True
        start = idx + 1
    return False


def has_selinux_relabel_mount(command: str) -> bool:
    """Report whether a container mount in command requests a relabel."""
    if MOUNT_RELABEL_PATTERN.search(command):
        return True
    for spec in extract_volume_specs(command):
        parts = spec.split(":")
        if len(parts) >= 3 and RELABEL_VOLUME_OPTIONS.intersection(
            parts[2].split(",")
        ):
            return True
    return any(
        RELABEL_VOLUME_OPTIONS.intersection(match.group(1).split(","))
        for match in VOLUME_OPTIONS_PATTERN.finditer(command)
    )


def has_host_bind_mount(text: str) -> bool:
    """Report whether a container command in text mounts a host path."""
    if not CONTAINER_CLI_PATTERN.search(text):
        return False
    if BIND_MOUNT_PATTERN.search(text) or DECLARED_MOUNT_PATTERN.search(text):
        return True
    for spec in extract_volume_specs(text):
        if ":" in spec:
            source = spec.split(":", 1)[0]
            if source.startswith(HOST_PATH_PREFIXES) or "/" in source:
                return True
    return any(
        source.startswith(HOST_PATH_PREFIXES) or "/" in source
        for source in VOLUME_SOURCE_PATTERN.findall(text)
    )


def is_temp_path(file_path: str) -> bool:
    """Report whether file_path lies below a system temp directory."""
    target = Path(file_path).resolve()
    return any(
        target.is_relative_to(directory.resolve())
        for directory in TEMP_DIRECTORIES
    )


def has_selinux_state_write(text: str) -> bool:
    """Report whether text writes a label, alters policy, or disables labels."""
    return bool(
        SELINUX_WRITE_PATTERN.search(text) or LABEL_DISABLE_PATTERN.search(text)
    )


def _resolve_commit_token_state(
    token: str, in_git: bool, in_commit: bool, skip_value: bool
) -> tuple[bool, bool, bool, bool]:
    """Advance git-commit scanner state for one shell token."""
    if token in SHELL_SEPARATORS:
        return False, False, False, False
    if skip_value:
        return in_git, in_commit, False, False
    if token.rsplit("/", 1)[-1] == "git":
        return True, False, False, False
    if in_git and not in_commit and token == "commit":
        return True, True, False, False
    if in_commit and token == "--":
        return in_git, False, False, False
    if in_commit and token.startswith("-") and not token.startswith("--"):
        has_no_verify, next_skip = inspect_short_flag_cluster(token)
        return in_git, in_commit, next_skip, has_no_verify
    return in_git, in_commit, False, False


def has_line_commit_no_verify_flag(line: str) -> bool:
    """Report whether a git commit in one shell line contains the flag -n."""
    in_git = in_commit = skip_value = False
    for token in parse_shell_tokens(line):
        in_git, in_commit, skip_value, hit = _resolve_commit_token_state(
            token, in_git, in_commit, skip_value
        )
        if hit:
            return True
    return False


def has_commit_no_verify_flag(command: str) -> bool:
    """Report whether a git commit in command contains the short flag -n."""
    joined = command.replace(LINE_CONTINUATION, " ")
    return any(
        has_line_commit_no_verify_flag(line) for line in joined.splitlines()
    )


def has_git_hook_bypass(command: str) -> bool:
    """Report whether command swaps or skips the repository git hooks."""
    joined = command.replace(LINE_CONTINUATION, " ")
    return bool(
        HOOKS_PATH_OVERRIDE_PATTERN.search(joined)
        or NO_VERIFY_PATTERN.search(joined)
        or COMMIT_TREE_PATTERN.search(joined)
        or has_commit_no_verify_flag(joined)
        or has_token_no_verify(joined)
    )


def find_shell_ban_reason(text: str) -> str | None:
    """Return a hard-ban reason for shell text, or None when allowed."""
    if any(
        bad in text for bad in HARD_DENY_COMMAND_SUBSTRINGS
    ) or has_destructive_push_or_rm(text):
        return "external-write.md: git push --force and rm -rf must never run."
    if has_selinux_relabel_mount(text):
        return (
            "61-container-runtime-and-selinux.md: the SELinux relabel options "
            ":z, :Z, and relabel= are globally prohibited on container mounts."
        )
    if has_host_bind_mount(text):
        return HOST_BIND_MOUNT_REASON
    if has_selinux_state_write(text):
        return (
            "61-container-runtime-and-selinux.md: SELinux label writes, "
            "policy changes, label=disable, and spc_t are prohibited in agent "
            "commands and agent-written scripts. Report the needed label "
            "to the owner."
        )
    if has_git_hook_bypass(text):
        return (
            "external-write.md: overriding core.hooksPath, skipping git hooks "
            "with --no-verify or -n, and committing through git commit-tree "
            "are prohibited."
        )
    return None
