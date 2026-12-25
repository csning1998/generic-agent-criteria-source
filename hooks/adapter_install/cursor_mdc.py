"""Render Cursor `.mdc` shells from scenario frontmatter."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


_ID = re.compile(r"(?m)^id:\s*([A-Za-z0-9_-]+)\s*$")
_CURSOR_KEY = re.compile(r"(?m)^(?P<indent>[ \t]+)cursor:(?P<rest>.*)$")
_GLOBS = re.compile(r'\bglobs:\s*"([^"]+)"')
_KEY_LINE = re.compile(r"^[a-zA-Z_]+:")


@dataclass(frozen=True)
class CursorScenario:
    """Parsed Cursor adapter fields from one scenario file."""

    scenario_id: str
    globs: str
    load: tuple[str, ...]


def extract_frontmatter(text: str) -> str | None:
    """Return YAML between the opening fences, or None."""
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end < 0:
        return None
    return text[4:end]


def _load_entries(block: str) -> tuple[str, ...]:
    """Collect dash items under `load:`, ignoring list indent."""
    items: list[str] = []
    in_load = False
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped == "load:":
            in_load = True
            continue
        if stripped.startswith("- ") and in_load:
            items.append(stripped[2:].strip())
            continue
        if _KEY_LINE.match(stripped):
            in_load = False
    return tuple(items)


def _extract_cursor_globs(block: str) -> str | None:
    """Return globs when a cursor adapter key exists, or None when absent."""
    match = _CURSOR_KEY.search(block)
    if match is None:
        return None
    flow = _GLOBS.search(match.group("rest"))
    if flow is not None:
        return flow.group(1)
    indent = match.group("indent")
    nested: list[str] = []
    for line in block[match.end() :].splitlines():
        if not line.strip():
            continue
        extra = line[len(indent) :] if line.startswith(indent) else ""
        if not extra[:1].isspace():
            break
        nested.append(line)
    nested_match = _GLOBS.search("\n".join(nested))
    if nested_match is None:
        raise ValueError("cursor adapter is missing globs")
    return nested_match.group(1)


def parse_cursor_scenario(text: str) -> CursorScenario | None:
    """Return Cursor fields when adapters.cursor is present."""
    raw = extract_frontmatter(text)
    if raw is None:
        return None
    globs = _extract_cursor_globs(raw)
    if globs is None:
        return None
    ident = _ID.search(raw)
    if ident is None:
        raise ValueError("cursor scenario is missing id")
    load = _load_entries(raw)
    if not load:
        raise ValueError(f"cursor scenario {ident.group(1)} is missing load")
    return CursorScenario(
        scenario_id=ident.group(1),
        globs=globs,
        load=load,
    )


def _record_scenario_row(
    row: dict[str, object], entries: list[CursorScenario]
) -> None:
    """Append a completed CursorScenario row and reset accumulator."""
    scenario_id = row["id"]
    globs = row["globs"]
    load = row["load"]
    if (
        isinstance(scenario_id, str)
        and isinstance(globs, str)
        and isinstance(load, list)
        and scenario_id
        and globs
        and load
    ):
        entries.append(
            CursorScenario(
                scenario_id=scenario_id,
                globs=globs,
                load=tuple(load),
            )
        )
    row["id"] = None
    row["globs"] = None
    row["load"] = []
    row["in_load"] = False


def _record_language_line(
    stripped: str,
    row: dict[str, object],
    entries: list[CursorScenario],
) -> None:
    """Update the row accumulator from one stripped frontmatter line."""
    if stripped.startswith("- id:"):
        _record_scenario_row(row, entries)
        row["id"] = stripped.split(":", 1)[1].strip()
        return
    if stripped.startswith("cursor_globs:"):
        match = re.search(r'"([^"]+)"', stripped)
        if match:
            row["globs"] = match.group(1)
        return
    if stripped == "load:":
        row["in_load"] = True
        return
    if row["in_load"] and stripped.startswith("- "):
        load = row["load"]
        if isinstance(load, list):
            load.append(stripped[2:].strip())
        return
    if _KEY_LINE.match(stripped) and not stripped.startswith("- "):
        row["in_load"] = False


def parse_languages_scenarios(text: str) -> list[CursorScenario]:
    """Parse Cursor scenarios from languages.md entries."""
    raw = extract_frontmatter(text)
    if raw is None or "entries:" not in raw:
        return []
    entries: list[CursorScenario] = []
    row: dict[str, object] = {
        "id": None,
        "globs": None,
        "load": [],
        "in_load": False,
    }
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped:
            _record_language_line(stripped, row, entries)
    _record_scenario_row(row, entries)
    return entries


LANGUAGES_REL = "hooks/criteria/2_context/scenarios/languages.md"


def load_cursor_scenarios(
    grok_root: Path,
) -> tuple[tuple[str, CursorScenario], ...]:
    """Load Cursor fields from the language dispatch table only."""
    path = grok_root.joinpath(*Path(LANGUAGES_REL).parts)
    if not path.is_file():
        raise ValueError(f"missing language dispatch table {LANGUAGES_REL}")
    parsed_rows = parse_languages_scenarios(path.read_text(encoding="utf-8"))
    if not parsed_rows:
        raise ValueError(f"no cursor entries in {LANGUAGES_REL}")
    return tuple((LANGUAGES_REL, parsed) for parsed in parsed_rows)


def render_cursor_mdc(scenario_path: Path, scenario_id: str) -> bytes:
    """Return thin `.mdc` bytes. L2 bodies remain in references/."""
    if not scenario_id:
        raise ValueError("cursor render is missing scenario_id")
    if scenario_path.name != "languages.md":
        raise ValueError(
            f"cursor render requires languages.md, got {scenario_path}"
        )
    parsed: CursorScenario | None = None
    for candidate in parse_languages_scenarios(
        scenario_path.read_text(encoding="utf-8")
    ):
        if candidate.scenario_id == scenario_id:
            parsed = candidate
            break
    if parsed is None:
        raise ValueError(
            f"no cursor adapter in {scenario_path} (scenario_id={scenario_id})"
        )
    lines = [
        "---",
        f"description: {parsed.scenario_id} L2 criteria",
        f'globs: "{parsed.globs}"',
        "alwaysApply: false",
        "---",
        "",
        "The Agent MUST open each `@` path prior to mutating a matching path.",
        "Duplication of the listed files in the `.mdc` body is prohibited.",
        "",
    ]
    for item in parsed.load:
        lines.append(f"@~/.agents/criteria/{item}")
    lines.append("")
    return "\n".join(lines).encode("utf-8")
