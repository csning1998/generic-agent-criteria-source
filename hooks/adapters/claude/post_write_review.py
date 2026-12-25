"""PostToolUse register and scenario-review hook for Claude Code and Cursor."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import sys
from pathlib import Path

from register_rules import BARE_IT_PATTERN
from register_rules import MARKDOWN_GLOBS
from register_rules import REMINDER
from register_rules import VIOLATION
from register_rules import find_register_violations
from register_rules import render_register_message
from scenario_parser import find_most_specific_scenario
from scenario_parser import load_scenarios_from_dir


__all__ = [
    "BARE_IT_PATTERN",
    "MARKDOWN_GLOBS",
    "REMINDER",
    "VIOLATION",
    "find_register_violations",
    "render_register_message",
]

CRITERIA_DIR = Path.home() / ".agents" / "criteria"
STATE_DIR: Path | None = None
STATE_PREFIX = "post-review"
WRITE_TOOLS = frozenset({"Edit", "Write", "StrReplace", "TabWrite"})
_SESSION_ID_KEY = "session_id"
_TOOL_INPUT_KEY = "tool_input"
_render_register_message = render_register_message


def load_scenarios() -> list[dict]:
    """Load the frontmatter of every criteria scenario under CRITERIA_DIR."""
    return load_scenarios_from_dir(CRITERIA_DIR)


def render_scenario_bundle_text(meta: dict) -> str:
    """Concatenate the referenced text of every file in the load list."""
    parts = []
    for rel in meta.get("load", []):
        ref_path = CRITERIA_DIR / rel
        if ref_path.exists():
            text = ref_path.read_text(encoding="utf-8")
            parts.append(f"=== {rel} ===\n{text}")
    return "\n\n".join(parts)


# Additional harnesses such as GitHub Copilot belong in a separate adapter
# module with dedicated envelope and response encoders rather than branching
# inside this path-based predicate.
def is_cursor_harness() -> bool:
    """Return True when this file lives under a Cursor hooks directory."""
    return "/.cursor/" in Path(__file__).resolve().as_posix()


def resolve_state_directory() -> Path:
    """Return the session state root for this materialized adapter."""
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


def resolve_marker_path(session_id: str, scenario_id: str) -> Path:
    """Return the state-marker path for session_id and scenario_id."""
    return (
        resolve_state_directory()
        / session_id
        / f"{STATE_PREFIX}__{scenario_id}"
    )


def is_scenario_surfaced(session_id: str, scenario_id: str) -> bool:
    """Return whether scenario_id was already surfaced for the given session."""
    return resolve_marker_path(session_id, scenario_id).exists()


def _provision_private_dir(path: Path) -> None:
    """Make path a real 0o700 directory owned by the current user."""
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.lstat().st_uid != os.getuid():
        raise PermissionError(f"{path} belongs to another user.")
    os.chmod(path, 0o700)


def record_surfaced_scenario(session_id: str, scenario_id: str) -> None:
    """Record scenario_id as surfaced for session_id."""
    root = resolve_state_directory()
    _provision_private_dir(root)
    _provision_private_dir(root / session_id)
    resolve_marker_path(session_id, scenario_id).touch(
        mode=0o600, exist_ok=True
    )


def claim_emit_slot(fingerprint: Path) -> bool:
    """Return True when this process wins the exclusive emit slot."""
    fingerprint.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(
            fingerprint,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError:
        return False
    os.close(fd)
    return True


def emit(additional_context: str, session_id: str = "unknown") -> None:
    """Print post-write context for Claude or Cursor PostToolUse."""
    digest = hashlib.sha256(additional_context.encode("utf-8")).hexdigest()[:16]
    root = resolve_state_directory()
    _provision_private_dir(root)
    _provision_private_dir(root / session_id)
    fingerprint = root / session_id / f"emit__{digest}"
    if not claim_emit_slot(fingerprint):
        return
    if is_cursor_harness():
        print(json.dumps({"additional_context": additional_context}))
        return
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": additional_context,
        }
    }
    print(json.dumps(payload))


def normalize_payload(raw: dict) -> dict:
    """Map Claude and Cursor PostToolUse envelopes onto one field set."""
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
    normalized_input = dict(tool_input)
    if path:
        normalized_input["file_path"] = str(path)
    if content:
        normalized_input["content"] = content
    mapped = dict(raw)
    mapped["tool_name"] = tool_name
    mapped[_SESSION_ID_KEY] = session_id
    mapped[_TOOL_INPUT_KEY] = normalized_input
    return mapped


def extract_register_target_text(file_path: str, tool_input: dict) -> str:
    """Return text for the register scan, preferring bytes on disk."""
    try:
        return Path(file_path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return tool_input.get("new_string") or tool_input.get("content") or ""


def main() -> None:
    """Run the PostToolUse register and scenario-load checks on stdin."""
    try:
        payload = normalize_payload(json.load(sys.stdin))
    except ValueError:
        return
    if payload.get("tool_name") not in WRITE_TOOLS:
        return
    tool_input = payload.get(_TOOL_INPUT_KEY, {})
    file_path = tool_input.get("file_path", "")
    if not file_path:
        return
    session_id = payload.get(_SESSION_ID_KEY, "unknown")

    is_markdown = any(
        fnmatch.fnmatch(Path(file_path).name, g) for g in MARKDOWN_GLOBS
    )
    violations = find_register_violations(
        extract_register_target_text(file_path, tool_input),
        is_markdown=is_markdown,
    )
    if violations:
        emit(render_register_message(violations), session_id=session_id)
        return

    scenarios = load_scenarios()
    meta = find_most_specific_scenario(scenarios, file_path)
    if meta is None:
        meta = next(
            (m for m in scenarios if m.get("id") == "local-mutate"), None
        )
    if meta is None:
        return

    scenario_id = meta["id"]
    file_name = Path(file_path).name

    if not is_scenario_surfaced(session_id, scenario_id):
        record_surfaced_scenario(session_id, scenario_id)
        rules = render_scenario_bundle_text(meta)
        emit(
            f"Post-write self-review ({scenario_id} scenario) for "
            f"{file_name}. Re-read the rules below against the file you "
            "just wrote. Fix any violation directly in the file now; do "
            "not just acknowledge the violation.\n\n"
            f"{rules}",
            session_id=session_id,
        )
    else:
        emit(
            f"Post-write self-review ({scenario_id} scenario) for {file_name}. "
            f"Rules already surfaced this session for '{scenario_id}'. "
            "Re-check this specific write against those rules and fix any "
            "violation directly, without re-reading the full text again.",
            session_id=session_id,
        )
