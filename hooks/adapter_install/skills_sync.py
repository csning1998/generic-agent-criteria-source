"""Per-skill symlink directory inspection and reconciliation helpers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from context_docs.resolve import resolve_catalog_skill_sources

from adapter_install.fs_ops import is_identical_entry
from adapter_install.fs_ops import is_symlink_target
from adapter_install.fs_ops import reconcile_skill_entry
from adapter_install.specs import DEST_GEMINI_SKILLS
from adapter_install.specs import DEST_GROK_SKILLS
from adapter_install.specs import AdapterSpec


STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_INCOMPLETE = "incomplete"
STATUS_COLLAPSED_SYMLINK = "collapsed-symlink"
STATUS_REGULAR_SAME = "regular-same"
STATUS_REGULAR_DIFFERS = "regular-differs"
STATUS_SOURCE_MISSING = "source-missing"
STATUS_UNEXPECTED_TYPE = "unexpected-type"
STATUS_SKIPPED = "skipped"
STATUS_APPLIED = "applied"
_SKILLS_APPLYABLE_STATUSES = frozenset(
    {
        STATUS_MISSING,
        STATUS_INCOMPLETE,
        STATUS_COLLAPSED_SYMLINK,
        STATUS_REGULAR_SAME,
    }
)


def is_skills_directory_spec(spec: AdapterSpec) -> bool:
    """Return True for the per-skill link directory."""
    return spec.source == "skills" and spec.dest in (
        DEST_GROK_SKILLS,
        DEST_GEMINI_SKILLS,
    )


def _resolve_skill_links(
    grok_root: Path, resolve_catalog: Callable[[Path], Path]
) -> dict[str, Path] | str:
    """Return link name to source path, or an error string."""
    skills = grok_root / "skills"
    links = {child.name: child.resolve() for child in skills.iterdir()}
    catalog = resolve_catalog(grok_root)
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
    if expected == STATUS_SOURCE_MISSING:
        return STATUS_SOURCE_MISSING
    return STATUS_UNEXPECTED_TYPE


def _find_skills_container_error(dest: Path) -> str | None:
    """Return drift status when dest is not a usable directory."""
    if dest.is_symlink():
        return STATUS_COLLAPSED_SYMLINK
    if not dest.exists():
        return STATUS_MISSING
    if not dest.is_dir():
        return STATUS_UNEXPECTED_TYPE
    return None


def _find_skill_child_drift(
    child: Path, source: Path, is_present: bool
) -> tuple[str, bool]:
    """Return (drift_status, needs_link) for a single expected skill."""
    if not is_present:
        return (STATUS_OK, True)
    if is_symlink_target(child, source):
        return (STATUS_OK, False)
    if child.is_symlink():
        return (STATUS_REGULAR_DIFFERS, False)
    if is_identical_entry(child, source):
        return (STATUS_OK, True)
    return (STATUS_REGULAR_DIFFERS, False)


def inspect_skills_directory(
    grok_root: Path,
    home: Path,
    resolve_catalog: Callable[[Path], Path],
    dest_rel: str = DEST_GROK_SKILLS,
) -> str:
    """Return drift for a skills directory as one symlink per skill."""
    expected = _resolve_skill_links(grok_root, resolve_catalog)
    if isinstance(expected, str):
        return _find_expected_links_error(expected)
    dest = home.joinpath(*Path(dest_rel).parts)
    container_error = _find_skills_container_error(dest)
    if container_error is not None:
        return container_error
    present = {child.name for child in dest.iterdir()}
    if dest_rel == DEST_GROK_SKILLS and (present - expected.keys()):
        return STATUS_REGULAR_DIFFERS
    needs_link = False
    for name, source in expected.items():
        child = dest / name
        drift, req_link = _find_skill_child_drift(
            child, source, name in present
        )
        if drift != STATUS_OK:
            return drift
        if req_link:
            needs_link = True
    return STATUS_INCOMPLETE if needs_link else STATUS_OK


def _provision_skills_directory(dest: Path) -> str | None:
    """Establish dest as a real directory, returning an error token if not."""
    if dest.is_symlink():
        dest.unlink()
    if not dest.exists():
        dest.mkdir(parents=True)
    if not dest.is_dir():
        return STATUS_UNEXPECTED_TYPE
    return None


def reconcile_skills_directory(
    grok_root: Path,
    home: Path,
    resolve_catalog: Callable[[Path], Path],
    dest_rel: str = DEST_GROK_SKILLS,
) -> str:
    """Create one symlink per skill. Leave unexpected names in place."""
    state = inspect_skills_directory(
        grok_root, home, resolve_catalog, dest_rel=dest_rel
    )
    if state == STATUS_OK:
        return STATUS_SKIPPED
    if state not in _SKILLS_APPLYABLE_STATUSES:
        return state
    expected = _resolve_skill_links(grok_root, resolve_catalog)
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
    return STATUS_APPLIED
