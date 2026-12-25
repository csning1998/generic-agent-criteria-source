"""Tests split from tests/test_claude_hooks.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from claude_support import _run_enforce_injection
from claude_support import _write_transcript
from claude_support import gate_check
from claude_support import post_write_review


def test_find_register_violations_flags_demonstrative_subject() -> None:
    """401(f) Impersonal Tone: a bare demonstrative MUST NOT be the subject."""
    text = "# This MUST NOT occur under any condition."
    violations = post_write_review.find_register_violations(text)
    assert any("subject position" in v for v in violations)


def test_find_register_violations_flags_demonstrative_object() -> None:
    """401(f) Impersonal Tone: a bare demonstrative MUST NOT be the object."""
    text = "# The caller MUST validate this."
    violations = post_write_review.find_register_violations(text)
    assert any("object position" in v for v in violations)


def test_find_register_violations_flags_stranded_preposition() -> None:
    """401(f) Prohibition of Preposition Stranding."""
    text = "# The lock acquisition happens in."
    violations = post_write_review.find_register_violations(text)
    assert any("stranded preposition" in v for v in violations)


def test_find_register_violations_flags_dash_and_arrow_glyphs() -> None:
    """401(g) Prohibited Symbols: em-dash, en-dash, and arrow glyphs."""
    text = "# The two states diverge — a rare case worth noting."
    violations = post_write_review.find_register_violations(text)
    assert any("dash" in v for v in violations)


def test_find_register_violations_flags_semicolon() -> None:
    """401(f) Prohibition of Punctuation-Forced Clauses."""
    text = "# The mutex guards the counter; the reader never blocks."
    violations = post_write_review.find_register_violations(text)
    assert any("semicolon" in v for v in violations)


def test_find_register_violations_flags_first_person_we() -> None:
    """401(f) Impersonal Tone: first-person pronouns MUST NOT be used."""
    text = "# We handle this differently from the standard case."
    violations = post_write_review.find_register_violations(text)
    assert any("first-person" in v for v in violations)


def test_find_register_violations_flags_bare_negation() -> None:
    """401(f) Prohibition of Bare Negation on a finite main clause."""
    text = "# The function declares no default value for the argument."
    violations = post_write_review.find_register_violations(text)
    assert any("bare 'no'" in v for v in violations)


def test_find_register_violations_flags_defensive_analogy() -> None:
    """401(d) Prohibition of the Defensive Analogy."""
    text = "# The retry loop behaves exactly like the poll loop above."
    violations = post_write_review.find_register_violations(text)
    assert any("analogy" in v for v in violations)


def test_find_register_violations_flags_sentence_initial_which() -> None:
    """401(f): a sentence-initial 'Which' has no antecedent to bind to."""
    text = "# Which means the cache entry is now stale."
    violations = post_write_review.find_register_violations(text)
    assert any("sentence-initial" in v for v in violations)


def test_find_register_violations_flags_possessive_apostrophe() -> None:
    """401(f) Prohibition of Colloquialisms: a genitive 's is colloquial."""
    text = "# The variable's type contains the attributes the module consumes."
    violations = post_write_review.find_register_violations(text)
    assert any("genitive" in v for v in violations)


def test_find_register_violations_flags_which_and_that_in_one_block() -> None:
    """A comment block MUST NOT mix 'which' and 'that', even across lines."""
    text = (
        "# declares a hosts variable which\n"
        "  # contains only the attributes that particular module consumes."
    )
    violations = post_write_review.find_register_violations(text)
    assert any("'which' and 'that'" in v for v in violations)


def test_find_register_violations_allows_which_alone_across_lines() -> None:
    """A 'which' clause spanning two lines, with no 'that', remains clean."""
    text = (
        "# A block which the operator wrote by hand MUST survive every "
        "concurrent mutation byte for\n"
        "# byte."
    )
    violations = post_write_review.find_register_violations(text)
    assert not any("'which' and 'that'" in v for v in violations)


def test_find_register_violations_flags_comment_block_over_limit() -> None:
    """A code comment block exceeding 3 lines trips MAX_COMMENT_BLOCK_LINES."""
    text = "// line one\n// line two\n// line three\n// line four\n"
    violations = post_write_review.find_register_violations(
        text, is_markdown=False
    )
    assert any("comment block exceeds" in v for v in violations)


def test_find_register_violations_allows_markdown_block_over_limit() -> None:
    """Markdown prose lines exceeding 3 lines MUST NOT trip limit."""
    text = (
        "Line one of markdown documentation.\n"
        "Line two of markdown documentation.\n"
        "Line three of markdown documentation.\n"
        "Line four of markdown documentation.\n"
    )
    violations = post_write_review.find_register_violations(
        text, is_markdown=True
    )
    assert not any("comment block exceeds" in v for v in violations)


def test_parse_frontmatter_reads_external_write_scenario() -> None:
    """A real multi-line-array criteria file parses id, globs, and load list."""
    root = Path(__file__).resolve().parents[3]
    meta = gate_check.parse_frontmatter(
        root
        / "hooks"
        / "criteria"
        / "2_context"
        / "scenarios"
        / "external-write.md"
    )
    assert meta["id"] == "external-write"
    assert "git " in meta["command_prefix"]
    assert "git push" in meta["command_glob"]
    assert "git status" in meta["readonly_command_glob"]
    assert (
        "1_model_behavior/106_Default_Read_Only_and_Authorization.md"
        in meta["load"]
    )


def test_load_scenarios_skips_files_without_id() -> None:
    """A criteria file lacking an `id:` key is excluded from the roster."""
    criteria_dir = gate_check.CRITERIA_DIR
    (criteria_dir / "a.md").write_text(
        '---\nid: a\npath_glob: ["*.a"]\n---\nbody\n'
    )
    (criteria_dir / "no-id.md").write_text("---\nfacets: [x]\n---\nbody\n")
    scenarios = gate_check.load_scenarios()
    assert [s["id"] for s in scenarios] == ["a"]


def test_find_most_specific_scenario_matching_extension_returns_scenario() -> (
    None
):
    """The first scenario whose path_glob matches the file name wins."""
    scenarios = [
        {"id": "markdown", "path_glob": ["*.md", "*.mdx"]},
        {"id": "typescript", "path_glob": ["*.ts", "*.tsx"]},
    ]
    assert (
        gate_check.find_most_specific_scenario(scenarios, "/repo/README.md")[
            "id"
        ]
        == "markdown"
    )
    assert (
        gate_check.find_most_specific_scenario(scenarios, "/repo/app.tsx")["id"]
        == "typescript"
    )
    assert (
        gate_check.find_most_specific_scenario(scenarios, "/repo/app.py")
        is None
    )


@pytest.mark.parametrize(
    "filename",
    [
        "exact-target.md",
        "alt-target.md",
        "prefix_NESTED_suffix.md",
    ],
)
def test_intercept_edit_write_narrow_scenario_denies_and_injects_context(
    specificity_gate_criteria: Path, filename: str, capsys
) -> None:
    """Narrow path_glob match denies with the narrow scenario load."""
    target = specificity_gate_criteria / filename
    payload = {
        "session_id": "s1",
        "tool_input": {"file_path": str(target), "content": "# title\n"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, gate_check.load_scenarios())
    out = json.loads(capsys.readouterr().out)
    context = out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "NARROW_LOAD_A_MARKER" in context
    assert "NARROW_LOAD_B_MARKER" in context


def test_intercept_edit_write_broad_scenario_injects_broad_context_only(
    specificity_gate_criteria: Path, capsys
) -> None:
    """A path matched only by *.md gets the broad scenario load."""
    scenarios = gate_check.load_scenarios()
    meta = gate_check.find_most_specific_scenario(scenarios, "/repo/other.md")
    assert meta["id"] == "broad-md"
    target = specificity_gate_criteria / "other.md"
    payload = {
        "session_id": "s1",
        "tool_input": {"file_path": str(target), "content": "# title\n"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios)
    out = json.loads(capsys.readouterr().out)
    context = out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "BROAD_LOAD_MARKER" in context
    assert "NARROW_LOAD_A_MARKER" not in context


def test_find_matching_command_scenario_matching_prefix_returns_scenario() -> (
    None
):
    """The first scenario whose command_glob substring matches wins."""
    scenarios = [
        {"id": "external-write", "command_glob": ["git push", "git commit"]}
    ]
    assert (
        gate_check.find_matching_command_scenario(
            scenarios, "git push origin main"
        )["id"]
        == "external-write"
    )
    assert (
        gate_check.find_matching_command_scenario(scenarios, "ls -la") is None
    )


def test_enforce_scenario_context_injection_first_call_denies_then_allows_retry(
    capsys,
) -> None:
    """Section 2: the 1st call denies and surfaces load text; the 2nd allows."""
    meta = {"id": "local-mutate", "load": []}
    first = _run_enforce_injection("session-1", meta, capsys)
    assert first["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (
        "local-mutate"
        in first["hookSpecificOutput"]["permissionDecisionReason"]
    )
    second = _run_enforce_injection("session-1", meta, capsys)
    assert second["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_enforce_scenario_context_injection_isolates_by_scenario_within_session(
    capsys,
) -> None:
    """Surfacing one scenario does not pre-clear a different scenario id."""
    meta_a = {"id": "scenario-a", "load": []}
    meta_b = {"id": "scenario-b", "load": []}
    _run_enforce_injection("session-1", meta_a, capsys)
    second = _run_enforce_injection("session-1", meta_b, capsys)
    assert second["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_enforce_scenario_context_injection_isolates_by_session(
    capsys,
) -> None:
    """A scenario surfaced under one session_id still denies under another."""
    meta = {"id": "local-mutate", "load": []}
    _run_enforce_injection("session-1", meta, capsys)
    other_session = _run_enforce_injection("session-2", meta, capsys)
    assert other_session["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_require_exec_phrase_returns_silently_when_phrase_present(
    tmp_path,
) -> None:
    """A transcript line containing an EXEC_PHRASES token needs no denial."""
    payload = {
        "transcript_path": _write_transcript(tmp_path, "請執行 git push")
    }
    gate_check.require_exec_phrase(payload, "'git push'")


def test_require_exec_phrase_denies_when_phrase_absent(capsys) -> None:
    """Claude: absent phrase denies with an AskUserQuestion instruction."""
    payload = {"transcript_path": ""}
    with pytest.raises(SystemExit):
        gate_check.require_exec_phrase(payload, "'git push'")
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (
        "AskUserQuestion"
        in out["hookSpecificOutput"]["permissionDecisionReason"]
    )
