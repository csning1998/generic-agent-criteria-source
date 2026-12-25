"""Deterministic write gates and shared citation helpers."""

from __future__ import annotations

import re


RULE_GENERIC_ENV_AND_PROVIDER = "Section 3 Item A.4"
RULE_RUNTIME_AND_SQL_SAFETY = "Section 3 Item A.6"


def has_added_match(before: str, after: str, pattern: re.Pattern[str]) -> bool:
    """Return True when after introduces a new pattern hit."""
    if not after or not pattern.search(after):
        return False
    before_hits = len(pattern.findall(before)) if before else 0
    after_hits = len(pattern.findall(after))
    return after_hits > before_hits


def render_cite(
    rule: str,
    text: str,
    pattern: re.Pattern[str] | None,
    message: str,
) -> str:
    """Build a deny reason with optional matching line numbers."""
    lines: list[str] = []
    if pattern is not None and text:
        for index, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                lines.append(str(index))
    location = f" lines {', '.join(lines)}" if lines else ""
    return (
        f"99-hook-contract.md {rule}{location}. {message} "
        "Do not rewrite the content to evade this rule."
    )
