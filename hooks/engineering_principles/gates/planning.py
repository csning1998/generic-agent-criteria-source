"""Planning-tree read gates and manifest resolution (99-hook-contract § 1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from engineering_principles.gates import render_cite
from engineering_principles.gates.manifest import ManifestError
from engineering_principles.gates.manifest import PlanningManifest
from engineering_principles.gates.manifest import find_governing_specifications
from engineering_principles.gates.manifest import find_planning_manifest
from engineering_principles.gates.manifest import find_specifications_in_command
from engineering_principles.gates.manifest import load_planning_manifest
from engineering_principles.runtime.config import ARCHITECTURE_STEM_RE
from engineering_principles.runtime.paths import is_governed_path
from engineering_principles.runtime.paths import normalize_posix
from engineering_principles.runtime.state import resolve_workspace_root


RULE_PREREQUISITE_READ = "Section 3 Item A.1"


def find_planning_root(start: Path) -> Path | None:
    """Walk parents until a planning tree with decisions or architecture."""
    cursor = start.resolve() if start.exists() else start
    seen: set[Path] = set()
    while cursor not in seen:
        seen.add(cursor)
        candidate = cursor / "planning"
        if (candidate / "decisions.md").is_file() or (
            candidate / "architecture.md"
        ).is_file():
            return candidate
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    return None


def load_architecture_repo_tokens(planning: Path) -> list[str]:
    """Return repo tokens encoded in architecture_*.md file names."""
    tokens: list[str] = []
    for item in planning.glob("architecture*.md"):
        match = ARCHITECTURE_STEM_RE.match(item.stem)
        if match is None:
            continue
        repo = match.group(1).split("_", 1)[0].strip()
        if repo and repo not in tokens:
            tokens.append(repo)
    return tokens


def is_planning_gate_required(path: str, planning: Path | None) -> bool:
    """Return True when a mutation needs planning reads first."""
    if planning is None or not path:
        return False
    posix_path = normalize_posix(path)
    try:
        resolved = Path(path).expanduser().resolve()
    except OSError:
        resolved = Path(posix_path)
    try:
        if resolved == planning.resolve() or (
            planning.resolve() in resolved.parents
        ):
            return True
    except OSError:
        if "/planning/" in posix_path:
            return True
    if not is_governed_path(posix_path):
        return False
    tokens = load_architecture_repo_tokens(planning)
    if not tokens:
        return True
    return any(token in posix_path for token in tokens)


def load_manifest_status(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Return the planning manifest or its error, or None without one."""
    starts = [resolve_workspace_root(payload)]
    if payload.get("cwd"):
        starts.append(Path(str(payload["cwd"])))
    for start in starts:
        try:
            found = find_planning_manifest(start)
            if found is not None:
                return {"manifest": load_planning_manifest(found)}
        except ManifestError as error:
            return {"manifest_error": str(error)}
    return None


def _resolve_read_set(state: dict[str, Any]) -> set[str]:
    reads: set[str] = set()
    for item in state.get("read_paths", []):
        path = Path(str(item)).expanduser()
        reads.add(str(path))
        try:
            reads.add(str(path.resolve()))
        except OSError:
            continue
    return reads


def _is_read(path: Path, reads: set[str]) -> bool:
    try:
        return str(path) in reads or str(path.resolve()) in reads
    except OSError:
        return str(path) in reads


def find_missing_manifest_reason(
    target: str,
    status: dict[str, Any],
    state: dict[str, Any],
    is_command: bool,
) -> str | None:
    """Return a deny reason when manifest-required reads are missing."""
    if "manifest_error" in status:
        if not is_governed_path(target):
            return None
        return render_cite(
            RULE_PREREQUISITE_READ,
            "",
            None,
            "The planning manifest is invalid, so the architecture gate "
            f"cannot resolve the required reads: {status['manifest_error']}. "
            "Fix the manifest before mutating this tree.",
        )
    manifest: PlanningManifest = status["manifest"]
    specs = (
        find_specifications_in_command(manifest, target)
        if is_command
        else find_governing_specifications(manifest, target)
    )
    if specs is None:
        return None
    reads = _resolve_read_set(state)
    missing: list[str] = []
    if not _is_read(manifest.adjudication, reads):
        missing.append(str(manifest.adjudication))
    if specs:
        missing += [str(s.path) for s in specs if not _is_read(s.path, reads)]
    elif not any(_is_read(s.path, reads) for s in manifest.specifications):
        shown = [str(s.path) for s in manifest.specifications[:4]]
        missing.append("at least one of: " + ", ".join(shown))
    if not missing:
        return None
    return render_cite(
        RULE_PREREQUISITE_READ,
        "",
        None,
        "Architecture gate: read these files with read_file before mutating "
        "this covered tree: "
        + "; ".join(missing)
        + ". Then state move, name, DAG, and whether this edit is in scope.",
    )


def inspect_planning_status(
    payload: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any]:
    """Return whether required planning files have been opened."""
    planning = find_planning_root(resolve_workspace_root(payload))
    if planning is None:
        cwd = payload.get("cwd")
        if cwd:
            planning = find_planning_root(Path(str(cwd)))
    if planning is None:
        return {
            "planning_root": None,
            "decisions_required": False,
            "architecture_required": False,
            "decisions_read": True,
            "architecture_read": True,
        }
    decisions = planning / "decisions.md"
    architecture_files = sorted(planning.glob("architecture*.md"))
    reads = {
        str(Path(item).expanduser()) for item in state.get("read_paths", [])
    }
    decisions_read = (not decisions.is_file()) or str(decisions) in reads
    architecture_read = (not architecture_files) or any(
        str(item) in reads for item in architecture_files
    )
    return {
        "planning_root": str(planning),
        "decisions_required": decisions.is_file(),
        "architecture_required": bool(architecture_files),
        "decisions_read": decisions_read,
        "architecture_read": architecture_read,
        "decisions_path": str(decisions) if decisions.is_file() else None,
        "architecture_paths": [str(item) for item in architecture_files],
        "repo_tokens": load_architecture_repo_tokens(planning),
    }


def find_missing_planning_reason(
    path: str, status: dict[str, Any]
) -> str | None:
    """Return a deny reason when required planning reads are missing."""
    root = status.get("planning_root")
    if root is None:
        return None
    if not is_planning_gate_required(path, Path(str(root))):
        return None
    missing: list[str] = []
    if status["decisions_required"] and not status["decisions_read"]:
        missing.append(status["decisions_path"])
    if status["architecture_required"] and not status["architecture_read"]:
        shown = status.get("architecture_paths") or []
        missing.append(
            "at least one of: " + ", ".join(shown[:4])
            if shown
            else "planning/architecture*.md"
        )
    if not missing:
        return None
    return render_cite(
        RULE_PREREQUISITE_READ,
        "",
        None,
        "Architecture gate: read these files with read_file before mutating "
        "this covered tree: "
        + "; ".join(missing)
        + ". Then state move, name, DAG, and whether this edit is in scope.",
    )


def find_planning_write_reason(
    payload: dict[str, Any], state: dict[str, Any], path: str
) -> str | None:
    """Return deny reason for uninspected planning or manifest files."""
    manifest_status = load_manifest_status(payload)
    if manifest_status is not None:
        return find_missing_manifest_reason(
            path, manifest_status, state, is_command=False
        )
    if is_governed_path(path):
        return find_missing_planning_reason(
            path, inspect_planning_status(payload, state)
        )
    return None
