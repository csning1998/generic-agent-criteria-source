"""Cursor PreToolUse gate for skill-module baked-state writes."""

from __future__ import annotations

import json
import sys
from pathlib import Path


# Static copies under ~/.cursor/hooks/ resolve live modules via ~/.grok/hooks;
# future adapters must remain self-contained or call a stable CLI entrypoint.
def _resolve_hooks_root() -> Path:
    """Return the Grok hooks tree which contains engineering_principles."""
    home = Path.home()
    grok = home / ".grok" / "hooks"
    if (grok / "engineering_principles").is_dir():
        return grok
    return Path(__file__).resolve().parents[2]


_HOOKS = _resolve_hooks_root()
if str(_HOOKS) not in sys.path:
    sys.path.insert(0, str(_HOOKS))

from engineering_principles.gates.stateless import find_module_stateless_reason
from engineering_principles.gates.stateless import is_skill_module_path


def _extract_path_and_text(payload: dict) -> tuple[str, str]:
    tool_input = payload.get("tool_input") or payload.get("arguments") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    path = str(
        tool_input.get("file_path")
        or tool_input.get("path")
        or tool_input.get("filePath")
        or ""
    )
    content = tool_input.get("content")
    if not isinstance(content, str):
        contents = tool_input.get("contents")
        content = contents if isinstance(contents, str) else ""
    new_string = tool_input.get("new_string")
    if isinstance(new_string, str) and new_string:
        content = new_string if not content else content
    return path, content if isinstance(content, str) else ""


def _emit_deny(reason: str) -> None:
    """Emit a Cursor PreToolUse deny JSON response."""
    print(
        json.dumps(
            {
                "permission": "deny",
                "user_message": reason,
                "agent_message": reason,
            }
        )
    )


def _resolve_target_path(raw_path: str) -> str:
    """Expand and resolve raw_path against cwd before module matching."""
    candidate = Path(raw_path).expanduser()
    try:
        return str(candidate.resolve())
    except OSError:
        return str(candidate)


def main() -> None:
    """Deny Cursor writes that bake state into a skill-module path."""
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        _emit_deny("skill-module gate: invalid JSON payload on stdin.")
        return
    if not isinstance(payload, dict):
        _emit_deny("skill-module gate: stdin payload must be a JSON object.")
        return
    path, text = _extract_path_and_text(payload)
    resolved_path = _resolve_target_path(path) if path else ""
    if not resolved_path or not is_skill_module_path(resolved_path):
        print(json.dumps({"permission": "allow"}))
        return
    reason = find_module_stateless_reason(resolved_path, text)
    if reason:
        _emit_deny(reason)
        return
    print(json.dumps({"permission": "allow"}))
