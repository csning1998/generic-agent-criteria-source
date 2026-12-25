"""Working-tree hash drift and overwrite invariants (§ 201(c)-(e))."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from engineering_principles.runtime.config import ALLOW_FULL_OVERWRITE_RE
from engineering_principles.runtime.payload import extract_latest_user_request
from engineering_principles.runtime.payload import extract_tool_input
from engineering_principles.runtime.payload import normalize_tool
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.runtime.state import resolve_workspace_root


def compute_file_sha256(path: Path) -> str:
    """Return the SHA-256 digest of the on-disk file bytes."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def record_read(payload: dict[str, Any], path: str) -> dict[str, Any]:
    """Record that the session opened a path with the read tool."""
    state = load_state(payload)
    resolved = str(Path(path).expanduser())
    reads = [str(item) for item in state.get("read_paths", [])]
    if resolved not in reads:
        reads.append(resolved)
    state["read_paths"] = reads

    tool_input_data = extract_tool_input(payload)
    is_partial = bool(
        tool_input_data.get("StartLine")
        or tool_input_data.get("EndLine")
        or tool_input_data.get("ContentOffset")
        or tool_input_data.get("ByteOffset")
    )
    candidate = Path(path).expanduser()
    if not is_partial and candidate.is_file():
        read_hashes = state.setdefault("read_hashes", {})
        digest = compute_file_sha256(candidate.resolve())
        if digest:
            read_hashes[str(candidate.resolve())] = digest

    persist_state(payload, state)
    return state


def record_mutation(payload: dict[str, Any], path: str) -> None:
    """Update recorded on-disk content hash after a successful tool mutation."""
    if not path:
        return
    candidate = Path(path).expanduser()
    if not candidate.is_file():
        return
    state = load_state(payload)
    read_hashes = state.setdefault("read_hashes", {})
    digest = compute_file_sha256(candidate.resolve())
    if digest:
        read_hashes[str(candidate.resolve())] = digest
    persist_state(payload, state)


def is_governed_working_tree_file(
    payload: dict[str, Any], candidate: Path
) -> bool:
    """Return True if candidate is an existing file inside the workspace."""
    if not candidate.is_file():
        return False
    workspace_root = resolve_workspace_root(payload).resolve()
    try:
        resolved = candidate.resolve()
        if not resolved.is_relative_to(workspace_root):
            return False
    except (ValueError, OSError):
        return False
    if ".git" in resolved.parts:
        return False
    artifact_dir = payload.get("artifactDirectoryPath")
    if artifact_dir:
        try:
            brain_root = Path(str(artifact_dir)).expanduser().resolve()
            if resolved.is_relative_to(brain_root):
                return False
        except (ValueError, OSError):
            pass
    return True


def is_overwrite_tool(tool: str, is_append: bool) -> bool:
    """Return True if tool performs whole-file replacement."""
    if tool == "writetofile":
        return True
    return tool == "writefile" and not is_append


def is_block_mutation_tool(tool: str, is_append: bool) -> bool:
    """Return True if tool mutates content blocks or appends to a file."""
    if tool in {"replacefilecontent", "multireplacefilecontent", "editfile"}:
        return True
    return tool == "writefile" and is_append


def find_overwrite_deny_reason(
    payload: dict[str, Any], path: str, tool: str
) -> str | None:
    """Return deny reason if overwrite lacks owner leave."""
    latest_request = extract_latest_user_request(payload)
    if ALLOW_FULL_OVERWRITE_RE.search(latest_request):
        return None
    tool_name = "write_file" if tool == "writefile" else "write_to_file"
    alt_tools = (
        "edit_file"
        if tool == "writefile"
        else "replace_file_content or multi_replace_file_content"
    )
    return (
        "201_Execute_Act_Predicates.md § 201(d). Whole-file "
        f"replacement via {tool_name} on existing working-tree "
        f"path '{path}' is prohibited. Use {alt_tools}. To allow full "
        "overwrite, the prompt in the current turn must contain "
        "'allow full overwrite' (§ 201(e))."
    )


def find_hash_drift_reason(
    path: str, candidate: Path, read_hashes: dict[str, str]
) -> str | None:
    """Return deny reason if on-disk hash differs from inspected hash."""
    resolved_str = str(candidate.resolve())
    current_hash = compute_file_sha256(candidate.resolve())
    recorded_hash = read_hashes[resolved_str]
    if current_hash != recorded_hash:
        return (
            "201_Execute_Act_Predicates.md § 201(c). Working-tree drift "
            f"detected: current on-disk content hash of '{path}' does not "
            "match the hash recorded during inspection in this session. "
            "Re-inspect before mutation."
        )
    return None


def find_read_before_write_reason(
    payload: dict[str, Any], path: str, candidate: Path, tool: str
) -> str | None:
    """Return deny reason if path was not inspected before block mutation."""
    state = load_state(payload)
    read_hashes = state.get("read_hashes", {})
    resolved_str = str(candidate.resolve())
    if resolved_str not in read_hashes:
        read_tool = (
            "read_file" if tool in {"editfile", "writefile"} else "view_file"
        )
        return (
            "201_Execute_Act_Predicates.md § 201(c). Read-before-write "
            f"invariant: path '{path}' must be inspected in full with a "
            f"read tool (e.g. {read_tool}) in the current session before "
            "mutation."
        )
    return find_hash_drift_reason(path, candidate, read_hashes)


def find_drift_gate_reason(payload: dict[str, Any], path: str) -> str | None:
    """Enforce working-tree drift and overwrite invariants (§ 201(c)(d)(e))."""
    if not path:
        return None
    candidate = Path(path).expanduser()
    if not is_governed_working_tree_file(payload, candidate):
        return None

    tool = normalize_tool(payload)
    tool_input_data = extract_tool_input(payload)
    is_append = bool(tool_input_data.get("Append"))

    if is_overwrite_tool(tool, is_append):
        return find_overwrite_deny_reason(payload, path, tool)

    if is_block_mutation_tool(tool, is_append):
        return find_read_before_write_reason(payload, path, candidate, tool)

    return None
