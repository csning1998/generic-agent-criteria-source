"""Scenario and frontmatter parsing helpers for Claude Code and Cursor hooks."""

from __future__ import annotations

import fnmatch
import re
import sys
from pathlib import Path


ARRAY_KEYS = (
    "path_glob",
    "command_prefix",
    "readonly_command_glob",
    "command_glob",
)


_KEY_LINE_PATTERN = re.compile(r"^[a-zA-Z_]+:")
_QUOTED_VALUE_PATTERN = re.compile(r'"([^"]+)"')


def _extract_frontmatter_block(path: Path) -> str | None:
    """Return raw YAML frontmatter between opening fences, or None."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    return text[3:end]


def _derive_empty_scenario_entry(entry_id: str | None = None) -> dict:
    """Return a blank scenario dictionary with default array fields."""
    entry: dict = {
        "load": [],
        "path_glob": [],
        "command_glob": [],
        "command_prefix": [],
        "readonly_command_glob": [],
    }
    if entry_id is not None:
        entry["id"] = entry_id
    return entry


def _record_frontmatter_line(
    stripped: str, data: dict, section: str | None
) -> str | None:
    """Apply one stripped frontmatter line to data and return next section."""
    if stripped.startswith("id:"):
        data["id"] = stripped.split(":", 1)[1].strip()
        return None
    if stripped == "load:":
        return "load"
    matched_key = next(
        (k for k in ARRAY_KEYS if stripped.startswith(k + ":")), None
    )
    if matched_key is not None:
        rest = stripped[len(matched_key) + 1 :].strip()
        data[matched_key] = _QUOTED_VALUE_PATTERN.findall(rest)
        return None if rest.endswith("]") else matched_key
    if stripped.startswith("- ") and section == "load":
        data["load"].append(stripped[2:].strip())
        return section
    if section in ARRAY_KEYS:
        data[section].extend(_QUOTED_VALUE_PATTERN.findall(stripped))
        return None if stripped.endswith("]") else section
    if _KEY_LINE_PATTERN.match(stripped):
        return None
    return section


def parse_frontmatter(path: Path) -> dict:
    """Parse YAML frontmatter arrays used by criteria scenario files."""
    block = _extract_frontmatter_block(path)
    if block is None:
        return {}
    data = _derive_empty_scenario_entry()
    section: str | None = None
    for line in block.splitlines():
        stripped = line.strip()
        if stripped:
            section = _record_frontmatter_line(stripped, data, section)
    if section in ARRAY_KEYS:
        print(
            f"WARNING: {path} has an unclosed '{section}' array "
            "(no closing ']' found); entries may be missing.",
            file=sys.stderr,
        )
    return data


def _record_language_line(
    stripped: str,
    current: dict | None,
    in_load: bool,
    entries: list[dict],
) -> tuple[dict | None, bool]:
    """Advance languages.md parsing state for one stripped line."""
    if stripped.startswith("- id:"):
        if current and current.get("id"):
            entries.append(current)
        entry_id = stripped.split(":", 1)[1].strip()
        return _derive_empty_scenario_entry(entry_id), False
    if current is None:
        return None, False
    if stripped.startswith("path_glob:"):
        rest = stripped.split(":", 1)[1].strip()
        current["path_glob"] = _QUOTED_VALUE_PATTERN.findall(rest)
        return current, False
    if stripped == "load:":
        return current, True
    if in_load and stripped.startswith("- "):
        current["load"].append(stripped[2:].strip())
        return current, True
    if not stripped.startswith("- "):
        return current, False
    return current, in_load


def parse_languages_entries(path: Path) -> list[dict]:
    """Parse entries from languages.md into scenario dictionaries."""
    block = _extract_frontmatter_block(path)
    if block is None:
        return []
    entries: list[dict] = []
    current: dict | None = None
    in_load = False
    for line in block.splitlines():
        stripped = line.strip()
        if stripped:
            current, in_load = _record_language_line(
                stripped, current, in_load, entries
            )
    if current and current.get("id"):
        entries.append(current)
    return entries


def load_scenarios_from_dir(criteria_dir: Path) -> list[dict]:
    """Load the frontmatter of every criteria scenario under criteria_dir."""
    if not criteria_dir.is_dir():
        return []
    scenarios = []
    scenarios_dir = criteria_dir / "2_context" / "scenarios"
    paths = (
        sorted(scenarios_dir.glob("*.md"))
        if scenarios_dir.is_dir()
        else sorted(criteria_dir.glob("*.md"))
    )
    for path in paths:
        if path.name == "languages.md":
            scenarios.extend(parse_languages_entries(path))
        else:
            meta = parse_frontmatter(path)
            if meta.get("id"):
                scenarios.append(meta)
    return scenarios


def compute_glob_specificity(pattern: str) -> int:
    """Score a path_glob pattern by its literal character count."""
    return sum(1 for char in pattern if char not in "*?")


def find_most_specific_scenario(
    scenarios: list[dict], file_path: str
) -> dict | None:
    """Return the scenario whose path_glob best matches file_path's name.

    When several scenarios match, the highest specificity score wins.
    A literal `merge-request.md` therefore beats a broad `*.md`.
    """
    name = Path(file_path).name
    best: dict | None = None
    best_score = -10_000
    for meta in scenarios:
        for pattern in meta.get("path_glob", []):
            if not fnmatch.fnmatch(name, pattern):
                continue
            score = compute_glob_specificity(pattern)
            if score > best_score:
                best_score = score
                best = meta
    return best
