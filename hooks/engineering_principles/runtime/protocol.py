"""Structured stdout emitters and harness exit-code helpers."""

from __future__ import annotations

import json
from typing import Any


def is_antigravity_payload(payload: dict[str, Any]) -> bool:
    """Return True if payload originates from an Antigravity harness."""
    return bool(payload.get("conversationId") or payload.get("workspacePaths"))


def resolve_pre_tool_exit_code(payload: dict[str, Any]) -> int:
    """Return 0 for Antigravity payloads and 2 for standard harnesses."""
    return 0 if is_antigravity_payload(payload) else 2


def emit_deny(reason: str, exit_code: int = 2) -> int:
    """Print a deny decision and return the specified exit code."""
    print(
        json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False)
    )
    return exit_code


def emit_stop_block(reason: str, is_agy: bool = False) -> int:
    """Print a Stop decision: continue for AGY (code 0) or block (code 2)."""
    decision = "continue" if is_agy else "block"
    print(
        json.dumps({"decision": decision, "reason": reason}, ensure_ascii=False)
    )
    return 0 if is_agy else 2


def emit_allow(extra: dict[str, Any] | None = None) -> int:
    """Print an allow decision and return exit code 0."""
    body: dict[str, Any] = {"decision": "allow"}
    if extra:
        body.update(extra)
    print(json.dumps(body, ensure_ascii=False))
    return 0
