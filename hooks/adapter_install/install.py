"""Materialize distill, skills, and thin shells without a shell copy."""

from __future__ import annotations

import argparse
from pathlib import Path

from context_docs.resolve import resolve_catalog_path
from context_docs.resolve import resolve_catalog_skill_sources

from adapter_install.fs_ops import clear_replaceable_tree
from adapter_install.fs_ops import is_dest_parent_under_home
from adapter_install.fs_ops import is_directory_trees_identical
from adapter_install.fs_ops import is_identical_entry
from adapter_install.fs_ops import is_symlink_target
from adapter_install.fs_ops import load_file_bytes
from adapter_install.fs_ops import persist_atomic_copy
from adapter_install.fs_ops import provision_dest_parents
from adapter_install.fs_ops import reconcile_skill_entry
from adapter_install.fs_ops import reconcile_symlink_target
from adapter_install.fs_ops import render_expected_payload
from adapter_install.specs import BLOCKED_DRIFT_STATUSES
from adapter_install.specs import DEST_GEMINI_SKILLS
from adapter_install.specs import DEST_GROK_SKILLS
from adapter_install.specs import MODE_COPY
from adapter_install.specs import MODE_CURSOR_MDC
from adapter_install.specs import MODE_SYMLINK
from adapter_install.specs import MODE_TEMPLATE
from adapter_install.specs import SORTED_SPECS
from adapter_install.specs import SPECS
from adapter_install.specs import AdapterSpec
from adapter_install.specs import resolve_dest
from adapter_install.specs import resolve_grok_root
from adapter_install.specs import resolve_source
from adapter_install.specs import validate_dest_rel


__all__ = [
    "AdapterSpec",
    "MODE_COPY",
    "MODE_CURSOR_MDC",
    "MODE_SYMLINK",
    "MODE_TEMPLATE",
    "SORTED_SPECS",
    "SPECS",
    "inspect_all_specs",
    "inspect_dest_drift",
    "inspect_spec_drift",
    "is_directory_trees_identical",
    "main",
    "parse_args",
    "reconcile_all_specs",
    "reconcile_spec",
    "render_expected_payload",
    "resolve_dest",
    "resolve_grok_root",
    "resolve_source",
    "validate_dest_rel",
]

_STATUS_OK = "ok"
_STATUS_MISSING = "missing"
_STATUS_INCOMPLETE = "incomplete"
_STATUS_COLLAPSED_SYMLINK = "collapsed-symlink"
_STATUS_REGULAR_SAME = "regular-same"
_STATUS_REGULAR_DIFFERS = "regular-differs"
_STATUS_SOURCE_MISSING = "source-missing"
_STATUS_DEST_ESCAPES = "dest-escapes"
_STATUS_UNEXPECTED_TYPE = "unexpected-type"
_STATUS_SKIPPED = "skipped"
_STATUS_APPLIED = "applied"
_SKILLS_APPLYABLE_STATUSES = frozenset(
    {
        _STATUS_MISSING,
        _STATUS_INCOMPLETE,
        _STATUS_COLLAPSED_SYMLINK,
        _STATUS_REGULAR_SAME,
    }
)
_clear_replaceable_tree = clear_replaceable_tree


def _inspect_symlink_state(dest: Path, source: Path) -> str:
    """Evaluate drift when spec expects a symlink."""
    if dest.is_symlink():
        try:
            return (
                _STATUS_OK
                if dest.resolve() == source.resolve()
                else "wrong-symlink"
            )
        except OSError:
            return "broken-symlink"
    if dest.is_file() or dest.is_dir():
        return (
            _STATUS_REGULAR_SAME
            if is_directory_trees_identical(dest, source)
            else _STATUS_REGULAR_DIFFERS
        )
    return _STATUS_UNEXPECTED_TYPE


def _inspect_copy_state(
    dest: Path,
    source: Path,
    mode: str,
    scenario_id: str | None,
    *,
    grok_root: Path | None = None,
) -> str:
    """Evaluate drift when spec expects a copy or rendered mdc."""
    if dest.is_symlink():
        return "symlink-for-copy"
    if dest.is_file() and source.is_file():
        expected = render_expected_payload(
            source, mode, scenario_id=scenario_id, grok_root=grok_root
        )
        return (
            _STATUS_OK if load_file_bytes(dest) == expected else "copy-differs"
        )
    return _STATUS_UNEXPECTED_TYPE


def inspect_dest_drift(
    dest: Path,
    source: Path,
    mode: str,
    *,
    scenario_id: str | None = None,
    grok_root: Path | None = None,
) -> str:
    """Return ok, missing, or a drift token for one dest."""
    if not dest.exists() and not dest.is_symlink():
        return _STATUS_MISSING
    if mode == MODE_SYMLINK:
        return _inspect_symlink_state(dest, source)
    if mode in (MODE_COPY, MODE_CURSOR_MDC, MODE_TEMPLATE):
        return _inspect_copy_state(
            dest, source, mode, scenario_id, grok_root=grok_root
        )
    return _STATUS_UNEXPECTED_TYPE


def inspect_spec_drift(grok_root: Path, home: Path, spec: AdapterSpec) -> str:
    """Return ok or a drift token. missing source is source-missing."""
    source = resolve_source(grok_root, spec)
    dest = resolve_dest(home, spec)
    if not source.exists():
        return _STATUS_SOURCE_MISSING
    if not is_dest_parent_under_home(home, dest):
        return _STATUS_DEST_ESCAPES
    if _is_skills_directory_spec(spec):
        return _inspect_skills_directory(grok_root, home, dest_rel=spec.dest)
    state = inspect_dest_drift(
        dest,
        source,
        spec.mode,
        scenario_id=spec.scenario_id,
        grok_root=grok_root,
    )
    if state == _STATUS_OK:
        return _STATUS_OK
    return state


def _is_applyable(state: str) -> bool:
    return state in (
        _STATUS_OK,
        _STATUS_MISSING,
        _STATUS_INCOMPLETE,
        _STATUS_COLLAPSED_SYMLINK,
        "wrong-symlink",
        "broken-symlink",
        "symlink-for-copy",
        _STATUS_REGULAR_SAME,
        "copy-differs",
    )


def _is_skills_directory_spec(spec: AdapterSpec) -> bool:
    """Return True for the per-skill link directory."""
    return spec.source == "skills" and spec.dest in (
        DEST_GROK_SKILLS,
        DEST_GEMINI_SKILLS,
    )


def _resolve_skill_links(grok_root: Path, home: Path) -> dict[str, Path] | str:
    """Return link name to source path, or an error string."""
    skills = grok_root / "skills"
    links = {child.name: child.resolve() for child in skills.iterdir()}
    catalog = resolve_catalog_path(grok_root)
    extra = resolve_catalog_skill_sources(catalog)
    if isinstance(extra, str):
        return extra
    for name, source in extra.items():
        previous = links.get(name)
        if previous is not None and previous != source:
            return f"skill name collision: {name}"
        links[name] = source
    return links


def _find_expected_links_error(expected: str) -> str:
    """Return drift status token for an expected links error string."""
    if expected.startswith("skill name collision:"):
        return "skill-name-conflict"
    if expected == _STATUS_SOURCE_MISSING:
        return _STATUS_SOURCE_MISSING
    return _STATUS_UNEXPECTED_TYPE


def _find_skills_container_error(dest: Path) -> str | None:
    """Return drift status when dest is not a usable directory."""
    if dest.is_symlink():
        return _STATUS_COLLAPSED_SYMLINK
    if not dest.exists():
        return _STATUS_MISSING
    if not dest.is_dir():
        return _STATUS_UNEXPECTED_TYPE
    return None


def _find_skill_child_drift(
    child: Path, source: Path, is_present: bool
) -> tuple[str, bool]:
    """Return (drift_status, needs_link) for a single expected skill."""
    if not is_present:
        return (_STATUS_OK, True)
    if is_symlink_target(child, source):
        return (_STATUS_OK, False)
    if child.is_symlink():
        return (_STATUS_REGULAR_DIFFERS, False)
    if is_identical_entry(child, source):
        return (_STATUS_OK, True)
    return (_STATUS_REGULAR_DIFFERS, False)


def _inspect_skills_directory(
    grok_root: Path, home: Path, dest_rel: str = DEST_GROK_SKILLS
) -> str:
    """Return drift for a skills directory as one symlink per skill."""
    expected = _resolve_skill_links(grok_root, home)
    if isinstance(expected, str):
        return _find_expected_links_error(expected)
    dest = home.joinpath(*Path(dest_rel).parts)
    container_error = _find_skills_container_error(dest)
    if container_error is not None:
        return container_error
    present = {child.name for child in dest.iterdir()}
    if dest_rel == DEST_GROK_SKILLS and (present - expected.keys()):
        return _STATUS_REGULAR_DIFFERS
    needs_link = False
    for name, source in expected.items():
        child = dest / name
        drift, req_link = _find_skill_child_drift(
            child, source, name in present
        )
        if drift != _STATUS_OK:
            return drift
        if req_link:
            needs_link = True
    if needs_link:
        return _STATUS_INCOMPLETE
    return _STATUS_OK


def _provision_skills_directory(dest: Path) -> str | None:
    """Establish dest as a real directory, returning an error token if not."""
    if dest.is_symlink():
        dest.unlink()
    if not dest.exists():
        dest.mkdir(parents=True)
    if not dest.is_dir():
        return _STATUS_UNEXPECTED_TYPE
    return None


def _reconcile_skills_directory(
    grok_root: Path, home: Path, dest_rel: str = DEST_GROK_SKILLS
) -> str:
    """Create one symlink per skill. Leave unexpected names in place."""
    state = _inspect_skills_directory(grok_root, home, dest_rel=dest_rel)
    if state == _STATUS_OK:
        return _STATUS_SKIPPED
    if state not in _SKILLS_APPLYABLE_STATUSES:
        return state
    expected = _resolve_skill_links(grok_root, home)
    if isinstance(expected, str):
        return state
    dest = home.joinpath(*Path(dest_rel).parts)
    container_error = _provision_skills_directory(dest)
    if container_error is not None:
        return container_error
    for name, source in expected.items():
        child = dest / name
        if is_symlink_target(child, source):
            continue
        reconcile_skill_entry(child, source)
    return _STATUS_APPLIED


def _resolve_spec_state_status(
    dest: Path, source: Path, spec: AdapterSpec, grok_root: Path
) -> str | None:
    """Return a terminal status when dest cannot or need not be written."""
    state = inspect_dest_drift(
        dest,
        source,
        spec.mode,
        scenario_id=spec.scenario_id,
        grok_root=grok_root,
    )
    if state == _STATUS_OK:
        return _STATUS_SKIPPED
    if state == _STATUS_REGULAR_DIFFERS:
        return _STATUS_REGULAR_DIFFERS
    if not _is_applyable(state):
        return state
    return None


def reconcile_spec(grok_root: Path, home: Path, spec: AdapterSpec) -> str:
    """Materializes a single specification destination.

    Returns the execution status token.
    """
    source = resolve_source(grok_root, spec)
    dest = resolve_dest(home, spec)
    if not source.exists():
        return _STATUS_SOURCE_MISSING
    if not is_dest_parent_under_home(home, dest):
        return _STATUS_DEST_ESCAPES
    if _is_skills_directory_spec(spec):
        return _reconcile_skills_directory(grok_root, home, dest_rel=spec.dest)
    early_status = _resolve_spec_state_status(dest, source, spec, grok_root)
    if early_status is not None:
        return early_status
    if not provision_dest_parents(home, dest):
        return _STATUS_DEST_ESCAPES
    if not is_dest_parent_under_home(home, dest):
        return _STATUS_DEST_ESCAPES
    post_status = _resolve_spec_state_status(dest, source, spec, grok_root)
    if post_status is not None:
        return post_status
    if spec.mode == MODE_SYMLINK:
        reconcile_symlink_target(source, dest)
        return _STATUS_APPLIED
    persist_atomic_copy(
        source,
        dest,
        spec.mode,
        scenario_id=spec.scenario_id,
        grok_root=grok_root,
    )
    return _STATUS_APPLIED


def inspect_all_specs(grok_root: Path, home: Path) -> int:
    """Print dest status. Return 1 when any dest is not ok."""
    failed = False
    for spec in SORTED_SPECS:
        status = inspect_spec_drift(grok_root, home, spec)
        if status == _STATUS_OK:
            print(f"ALIGNED {spec.dest}")
            continue
        failed = True
        print(f"DRIFT   {spec.dest}: {status}")
    return 1 if failed else 0


def _render_outcomes(outcomes: dict[str, str]) -> list[str]:
    """Render each outcome line in sorted dest order."""
    return [f"{outcomes[dest]}{dest}" for dest in sorted(outcomes)]


def _find_blocked_specs(grok_root: Path, home: Path) -> list[tuple[str, str]]:
    """Return blocked destination and status pairs for unready specs."""
    blocked: list[tuple[str, str]] = []
    for spec in SORTED_SPECS:
        status = inspect_spec_drift(grok_root, home, spec)
        if status in BLOCKED_DRIFT_STATUSES:
            blocked.append((spec.dest, status))
    return blocked


def _reconcile_specs_batch(grok_root: Path, home: Path) -> int:
    """Apply each spec in order, returning 0 on success or 1 on abort."""
    outcomes: dict[str, str] = {}
    for spec in SPECS:
        result = reconcile_spec(grok_root, home, spec)
        if result in (_STATUS_SKIPPED, _STATUS_APPLIED):
            outcomes[spec.dest] = (
                "SKIPPED " if result == _STATUS_SKIPPED else "APPLIED "
            )
            continue
        for line in _render_outcomes(outcomes):
            print(line)
        print(f"ABORTED {spec.dest}: {result}")
        return 1
    for line in _render_outcomes(outcomes):
        print(line)
    return 0


def reconcile_all_specs(grok_root: Path, home: Path) -> int:
    """Refuse mismatched dests, then materialize. Return 1 on abort."""
    blocked = _find_blocked_specs(grok_root, home)
    if blocked:
        for dest, status in blocked:
            print(f"ABORTED {dest}: {status}")
        return 1
    return _reconcile_specs_batch(grok_root, home)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse check or apply. Default command is check."""
    parser = argparse.ArgumentParser(
        description=(
            "Materialize harness adapter files from the Grok SSoT tree."
        )
    )
    parser.add_argument(
        "command",
        choices=("check", "apply"),
        nargs="?",
        default="check",
    )
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--grok-root", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry. check is the default verb."""
    args = parse_args(argv)
    grok_root = (
        args.grok_root.resolve() if args.grok_root else resolve_grok_root()
    )
    home = args.home.resolve() if args.home else Path.home()
    if args.command == "apply":
        return reconcile_all_specs(grok_root, home)
    return inspect_all_specs(grok_root, home)


if __name__ == "__main__":
    raise SystemExit(main())
