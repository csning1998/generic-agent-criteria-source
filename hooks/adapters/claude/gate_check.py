"""PreToolUse gate for Claude Code and Cursor materialized from criteria."""

from __future__ import annotations

import fnmatch
import json
import os
import sys
from pathlib import Path
from typing import NoReturn

from command_guards import CURSOR_MCP_WRITE_MARKERS
from command_guards import HARD_DENY_COMMAND_SUBSTRINGS
from command_guards import HOST_BIND_MOUNT_REASON
from command_guards import TEMP_DIRECTORIES
from command_guards import find_shell_ban_reason
from command_guards import has_commit_no_verify_flag
from command_guards import has_git_hook_bypass
from command_guards import has_host_bind_mount
from command_guards import has_line_commit_no_verify_flag
from command_guards import has_selinux_relabel_mount
from command_guards import has_selinux_state_write
from command_guards import inspect_short_flag_cluster
from command_guards import is_temp_path
from command_guards import is_tool_name_marker
from command_guards import parse_shell_tokens
from scenario_parser import find_most_specific_scenario
from scenario_parser import load_scenarios_from_dir
from scenario_parser import parse_frontmatter
from scenario_parser import parse_languages_entries


__all__ = [
    "CURSOR_MCP_WRITE_MARKERS",
    "HARD_DENY_COMMAND_SUBSTRINGS",
    "TEMP_DIRECTORIES",
    "find_most_specific_scenario",
    "has_commit_no_verify_flag",
    "has_git_hook_bypass",
    "has_host_bind_mount",
    "has_line_commit_no_verify_flag",
    "has_selinux_relabel_mount",
    "has_selinux_state_write",
    "inspect_short_flag_cluster",
    "is_temp_path",
    "load_scenarios",
    "parse_frontmatter",
    "parse_languages_entries",
    "parse_shell_tokens",
]

CRITERIA_DIR = Path.home() / ".agents" / "criteria"
STATE_DIR: Path | None = None
NOTEBOOK_GLOBS = ("*.ipynb",)
EXEC_PHRASES = (
    "Approve",
    "Accept",
    "Agree",
    "Consent",
    "Permit",
    "Execute",
    "去執行",
    "跑這個",
    "請執行",
    "執行吧",
)
WRITE_TOOLS = frozenset({"Edit", "Write", "StrReplace", "TabWrite"})
SHELL_TOOLS = frozenset({"Bash", "Shell"})
_HOOK_OUTPUT_KEY = "hookSpecificOutput"
_TOOL_INPUT_KEY = "tool_input"
_SESSION_ID_KEY = "session_id"


def load_scenarios() -> list[dict]:
    """Load every criteria scenario's frontmatter under CRITERIA_DIR."""
    return load_scenarios_from_dir(CRITERIA_DIR)


def find_matching_command_scenario(
    scenarios: list[dict], command: str
) -> dict | None:
    """Return the first scenario whose command_glob matches command."""
    for meta in scenarios:
        for pattern in meta.get("command_glob", []):
            if pattern in command:
                return meta
    return None


def render_scenario_bundle_text(meta: dict) -> str:
    """Concatenate the referenced text of every file in meta's load list."""
    parts = []
    for rel in meta.get("load", []):
        ref_path = CRITERIA_DIR / rel
        if ref_path.exists():
            parts.append(
                f"=== {rel} ===\n{ref_path.read_text(encoding='utf-8')}"
            )
    return "\n\n".join(parts)


def resolve_state_directory() -> Path:
    """Return the session marker tree for this materialized adapter."""
    if STATE_DIR is not None:
        return STATE_DIR
    harness = "cursor" if is_cursor_harness() else "claude"
    return _resolve_private_base() / f"{harness}-gate-state"


def _resolve_private_base() -> Path:
    """Return XDG_RUNTIME_DIR, or the user cache directory without it."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime)
    cache = os.environ.get("XDG_CACHE_HOME")
    return Path(cache) if cache else Path.home() / ".cache"


def _provision_private_dir(path: Path) -> None:
    """Make path a real 0o700 directory owned by the current user."""
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.lstat().st_uid != os.getuid():
        raise PermissionError(f"{path} belongs to another user.")
    os.chmod(path, 0o700)


def resolve_marker_path(session_id: str, scenario_id: str) -> Path:
    """Return the session-scoped gate-state marker path for a scenario."""
    return resolve_state_directory() / session_id / scenario_id


def is_scenario_surfaced(session_id: str, scenario_id: str) -> bool:
    """Return whether scenario_id has already been surfaced this session."""
    return resolve_marker_path(session_id, scenario_id).exists()


def record_surfaced_scenario(session_id: str, scenario_id: str) -> None:
    """Record that scenario_id has been surfaced this session."""
    root = resolve_state_directory()
    _provision_private_dir(root)
    _provision_private_dir(root / session_id)
    resolve_marker_path(session_id, scenario_id).touch(
        mode=0o600, exist_ok=True
    )


def load_transcript_events(transcript_path: str) -> list[dict]:
    """Load JSON objects from a Claude Code transcript file."""
    if not transcript_path:
        return []
    path = Path(transcript_path)
    if not path.is_file():
        return []
    events: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def extract_latest_user_prompt(events: list[dict]) -> str:
    """Extract and aggregate all user-attributable text within the turn."""
    buffer: list[str] = []
    for event in events:
        if event.get("type") != "user":
            continue
        content = event.get("message", {}).get("content")
        if isinstance(content, str):
            buffer = [content]
            continue
        if not isinstance(content, list):
            continue
        has_real_text = any(
            isinstance(b, dict) and b.get("type") != "tool_result"
            for b in content
        )
        piece = "".join(_extract_block_text(block) for block in content)
        buffer = [piece] if has_real_text else buffer + [piece]
    return "".join(buffer)


def _extract_block_text(block: object) -> str:
    if not isinstance(block, dict):
        return ""
    if block.get("type") == "tool_result":
        inner = block.get("content")
        if isinstance(inner, str):
            return inner
        if isinstance(inner, list):
            return "".join(_extract_block_text(b) for b in inner)
        return ""
    return block.get("text", "")


# Additional harnesses such as GitHub Copilot belong in a separate adapter
# module with dedicated envelope and response encoders rather than branching
# inside this path-based predicate.
def is_cursor_harness() -> bool:
    """Return True when this file lives under a Cursor hooks directory."""
    return "/.cursor/" in Path(__file__).resolve().as_posix()


def emit_deny(reason: str, additional_context: str | None = None) -> NoReturn:
    """Emit a PreToolUse deny decision and exit."""
    if is_cursor_harness():
        message = (
            f"{reason}\n\n{additional_context}"
            if additional_context
            else reason
        )
        print(
            json.dumps(
                {
                    "permission": "deny",
                    "agent_message": message,
                    "user_message": reason,
                }
            )
        )
        sys.exit(0)
    payload = {
        _HOOK_OUTPUT_KEY: {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    if additional_context:
        payload[_HOOK_OUTPUT_KEY]["additionalContext"] = additional_context
    print(json.dumps(payload))
    sys.exit(0)


def emit_allow() -> NoReturn:
    """Emit a PreToolUse allow decision and exit."""
    if is_cursor_harness():
        print(json.dumps({"permission": "allow"}))
        sys.exit(0)
    print(
        json.dumps(
            {
                _HOOK_OUTPUT_KEY: {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "allow",
                }
            }
        )
    )
    sys.exit(0)


def is_cursor_mcp_external_write(tool_name: str) -> bool:
    """Return True for Cursor MCP tools which mutate GitLab or GitHub state."""
    if not is_cursor_harness():
        return False
    lowered = tool_name.lower()
    return any(
        is_tool_name_marker(lowered, marker)
        for marker in CURSOR_MCP_WRITE_MARKERS
    )


def enforce_scenario_context_injection(session_id: str, meta: dict) -> None:
    """Allow a scenario's 2nd call this session; deny and surface the 1st."""
    if is_scenario_surfaced(session_id, meta["id"]):
        emit_allow()
    record_surfaced_scenario(session_id, meta["id"])
    emit_deny(
        f"Routed scenario '{meta['id']}' per README.md Section 2; "
        "content surfaced below, retry the same call now.",
        render_scenario_bundle_text(meta),
    )


def intercept_edit_write(payload: dict, scenarios: list[dict]) -> None:
    """Gate an Edit/Write tool call against path_glob-routed scenarios."""
    session_id = payload.get(_SESSION_ID_KEY, "unknown")
    tool_input = payload.get(_TOOL_INPUT_KEY, {})
    file_path = tool_input.get("file_path", "")
    if any(fnmatch.fnmatch(Path(file_path).name, g) for g in NOTEBOOK_GLOBS):
        emit_deny(
            "notebook.md: disk mutation of .ipynb is prohibited in every case; "
            "use Literature Programming in-session instead."
        )
    if is_temp_path(file_path):
        enforce_shell_bans(
            tool_input.get("content") or tool_input.get("new_string") or ""
        )
    meta = find_most_specific_scenario(scenarios, file_path)
    if meta is None:
        meta = next(
            (m for m in scenarios if m.get("id") == "local-mutate"), None
        )
    if meta is None:
        emit_allow()
    enforce_scenario_context_injection(session_id, meta)


def emit_cursor_external_write_denial(reason: str) -> NoReturn:
    """Deny a Cursor external execute act without a readable native signal."""
    emit_deny(
        f"external-write.md: {reason} requires a Cursor native authorization "
        "signal which PreToolUse can read. AskQuestion selections and "
        "AskUserQuestion results are not that signal. Do not invoke "
        "AskQuestion. Do not retry this call as a substitute."
    )


def require_exec_phrase(payload: dict, reason: str) -> None:
    """Authorize an external execute act on a runtime-specific path."""
    if is_cursor_harness():
        emit_cursor_external_write_denial(reason)
    events = load_transcript_events(payload.get("transcript_path") or "")
    prompt_text = extract_latest_user_prompt(events)
    if any(phrase in prompt_text for phrase in EXEC_PHRASES):
        return
    emit_deny(
        f"external-write.md: {reason} requires explicit execution "
        "authorization in the current user turn. Call AskUserQuestion now "
        "with an option whose label is exactly Approve "
        "(plus a Deny option), state what will run and that it is "
        "irreversible if applicable, then retry this call after the "
        "answer comes back. Do not wait for the owner to type the phrase "
        "unprompted."
    )


def emit_host_bind_mount_denial() -> NoReturn:
    """Deny a host bind mount from an agent command or agent-written script."""
    emit_deny(HOST_BIND_MOUNT_REASON)


def enforce_shell_bans(text: str) -> None:
    """Deny shell text, a command or a temp script, which breaks a hard ban."""
    reason = find_shell_ban_reason(text)
    if reason is not None:
        emit_deny(reason)


def intercept_bash(payload: dict, scenarios: list[dict]) -> None:
    """Gate a Bash tool call against the hard-deny list and command_glob."""
    session_id = payload.get(_SESSION_ID_KEY, "unknown")
    command = payload.get(_TOOL_INPUT_KEY, {}).get("command", "")
    enforce_shell_bans(command)

    ext_write = next(
        (m for m in scenarios if m.get("id") == "external-write"), None
    )
    if ext_write is not None and any(
        prefix in command for prefix in ext_write.get("command_prefix", [])
    ):
        # Allowlist model: a git/glab/gh invocation is authorized only against
        # a known read-only pattern. An unmatched command requires approval.
        if any(
            p in command for p in ext_write.get("readonly_command_glob", [])
        ) and not any(p in command for p in ext_write.get("command_glob", [])):
            emit_allow()
        matched_pattern = next(
            (p for p in ext_write.get("command_glob", []) if p in command),
            "this git/glab/gh command (not on the read-only allowlist)",
        )
        require_exec_phrase(payload, f"'{matched_pattern}'")
        enforce_scenario_context_injection(session_id, ext_write)
        return

    meta = find_matching_command_scenario(scenarios, command)
    if meta is None:
        emit_allow()
    enforce_scenario_context_injection(session_id, meta)


def normalize_payload(raw: dict) -> dict:
    """Map Claude and Cursor PreToolUse envelopes onto one field set."""
    tool_name = str(
        raw.get("tool_name") or raw.get("toolName") or raw.get("tool") or ""
    )
    session_id = str(
        raw.get(_SESSION_ID_KEY)
        or raw.get("conversation_id")
        or raw.get("conversationId")
        or "unknown"
    )
    tool_input = raw.get(_TOOL_INPUT_KEY) or raw.get("arguments") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    path = (
        tool_input.get("file_path")
        or tool_input.get("path")
        or tool_input.get("filePath")
        or ""
    )
    content = tool_input.get("content")
    if not isinstance(content, str):
        contents = tool_input.get("contents")
        content = contents if isinstance(contents, str) else ""
    command_text = tool_input.get("command") or raw.get("command") or ""
    normalized_input = dict(tool_input)
    if path:
        normalized_input["file_path"] = str(path)
    if content:
        normalized_input["content"] = content
    if isinstance(command_text, str) and command_text:
        normalized_input["command"] = command_text
    mapped = dict(raw)
    mapped["tool_name"] = tool_name
    mapped[_SESSION_ID_KEY] = session_id
    mapped[_TOOL_INPUT_KEY] = normalized_input
    return mapped


def main() -> None:
    """Read the PreToolUse payload from stdin and dispatch by tool_name."""
    payload = normalize_payload(json.load(sys.stdin))
    tool_name = payload.get("tool_name", "")
    scenarios = load_scenarios()
    if tool_name in WRITE_TOOLS:
        intercept_edit_write(payload, scenarios)
    elif tool_name in SHELL_TOOLS:
        intercept_bash(payload, scenarios)
    elif is_cursor_mcp_external_write(tool_name):
        require_exec_phrase(payload, f"MCP tool '{tool_name}'")
        emit_allow()
    else:
        emit_allow()
