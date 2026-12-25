"""Tests for the Claude Code gate-check and post-write-review hooks.

Loaded from their hyphenated filenames via importlib, since neither is a
valid Python module identifier for a plain `import` statement.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest


def _load(name: str, rel_path: str):
    root = Path(__file__).resolve().parent.parent
    path = root / rel_path
    parent = str(path.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate_check = _load("gate_check", "hooks/adapters/claude/gate_check.py")
post_write_review = _load(
    "post_write_review", "hooks/adapters/claude/post_write_review.py"
)


@pytest.fixture(autouse=True)
def _isolated_state_dirs(tmp_path, monkeypatch):
    """Redirect both hooks' state and criteria dirs under tmp_path.

    Both modules default STATE_DIR to a fixed, uid-namespaced /tmp path
    shared with this developer's live Claude Code session; running the
    hooks unmodified here would pollute or read that real session state.
    """
    criteria_dir = tmp_path / "criteria"
    criteria_dir.mkdir()
    monkeypatch.setattr(gate_check, "STATE_DIR", tmp_path / "gate-state")
    monkeypatch.setattr(gate_check, "CRITERIA_DIR", criteria_dir)
    monkeypatch.setattr(post_write_review, "STATE_DIR", tmp_path / "post-state")
    monkeypatch.setattr(post_write_review, "CRITERIA_DIR", criteria_dir)


def test_bare_it_pattern_matches_line_start_comment() -> None:
    """Post owns register: a comment beginning the line still matches."""
    bare = "it"
    sample = "# " + bare + " does something"
    assert post_write_review.BARE_IT_PATTERN.search(sample)


def test_bare_it_pattern_matches_inline_trailing_comment() -> None:
    """Regression for !16.

    A comment trailing code on the same line was previously invisible
    since the pattern anchored to the line start.
    """
    bare = "it"
    sample = "x = 1  # " + bare + " does something"
    assert post_write_review.BARE_IT_PATTERN.search(sample)


def test_bare_it_pattern_ignores_code_without_a_comment() -> None:
    """A bare pronoun token with no preceding comment marker is not flagged."""
    sample = "it = compute_it_value()"
    assert not post_write_review.BARE_IT_PATTERN.search(sample)


def test_gate_check_does_not_export_register_helpers() -> None:
    """Register checks live on PostToolUse only, not PreToolUse gate-check."""
    assert not hasattr(gate_check, "BARE_IT_PATTERN")
    assert not hasattr(gate_check, "find_bare_it_violation")
    assert not hasattr(gate_check, "resulting_text")
    assert not hasattr(gate_check, "COMMENT_CHECK_SKIP_GLOBS")


# intercept_edit_write end-to-end (gate-check.py)


def _run_intercept_edit_write(payload, capsys):
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios=[])
    return json.loads(capsys.readouterr().out)


def test_intercept_edit_write_allows_inline_trailing_it(
    tmp_path, capsys
) -> None:
    """Pre allows a bare-pronoun comment; Post register reviews after write."""
    target = tmp_path / "sample.py"
    target.write_text("result = calc()  # explains behavior\n")
    payload = {
        "session_id": "s1",
        "tool_input": {
            "file_path": str(target),
            "old_string": "behavior",
            "new_string": "it",
        },
    }
    out = _run_intercept_edit_write(payload, capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_intercept_edit_write_allows_clean_edit(tmp_path, capsys) -> None:
    """No scenario match allows an Edit through PreToolUse."""
    target = tmp_path / "sample.py"
    target.write_text("result = calc()  # explains behavior\n")
    payload = {
        "session_id": "s1",
        "tool_input": {
            "file_path": str(target),
            "old_string": "behavior",
            "new_string": "the outcome",
        },
    }
    out = _run_intercept_edit_write(payload, capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


HOOK_SCRIPT_WITH_BIND_MOUNT = (
    "#!/bin/sh\n"
    'podman run --rm -v "${REPO_ROOT}/.git:/repo/.git:ro" -w /repo \\\n'
    "    docker.io/zricethezav/gitleaks:v8.30.1 protect --staged\n"
)


@pytest.mark.parametrize("field", ["content", "new_string"])
def test_intercept_edit_write_denies_bind_mount_script_in_temp_dir(
    field: str, tmp_path, capsys
) -> None:
    """A script written below the temp directory must not use a bind mount."""
    payload = {
        "session_id": "s1",
        "tool_input": {
            "file_path": str(tmp_path / "hooks" / "pre-commit"),
            field: HOOK_SCRIPT_WITH_BIND_MOUNT,
        },
    }
    out = _run_intercept_edit_write(payload, capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "bind mount" in out["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize(
    ("script", "reason_word"),
    [
        ("#!/bin/sh\nchcon -t container_file_t -R .git\n", "SELinux"),
        ("#!/bin/sh\npodman run -v /srv/a:/a:Z image:1\n", "relabel"),
        ("#!/bin/sh\ngit -c core.hooksPath=/tmp/h commit -m x\n", "hook"),
        ("#!/bin/sh\ngit commit --no-verify -m x\n", "hook"),
        (
            "#!/bin/sh\npodman run --security-opt label=type:spc_t img:1\n",
            "SELinux",
        ),
    ],
)
def test_intercept_edit_write_denies_shell_ban_in_temp_script(
    script: str, reason_word: str, tmp_path, capsys
) -> None:
    """A temp script falls under every shell ban which a command falls under."""
    payload = {
        "session_id": "s1",
        "tool_input": {
            "file_path": str(tmp_path / "run.sh"),
            "content": script,
        },
    }
    out = _run_intercept_edit_write(payload, capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert reason_word in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_intercept_edit_write_allows_bind_mount_outside_temp_dir(
    capsys,
) -> None:
    """A repository file such as a CI definition keeps its own mount lines."""
    payload = {
        "session_id": "s1",
        "tool_input": {
            "file_path": str(Path.home() / "repo" / ".githooks" / "pre-commit"),
            "content": HOOK_SCRIPT_WITH_BIND_MOUNT,
        },
    }
    out = _run_intercept_edit_write(payload, capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


# post_write_review.main: malformed stdin and state hardening


def test_main_returns_silently_on_malformed_json(monkeypatch, capsys) -> None:
    """Regression for !16: malformed stdin must not crash the hook."""
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    post_write_review.main()
    assert capsys.readouterr().out == ""


def test_main_returns_silently_on_empty_stdin(monkeypatch, capsys) -> None:
    """Regression for !16: empty stdin must not crash the hook."""
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    post_write_review.main()
    assert capsys.readouterr().out == ""


def test_provision_private_dir_replaces_preexisting_symlink(tmp_path) -> None:
    """Regression for !16.

    A pre-planted symlink at the state path must not be written
    through; it is discarded and replaced by a real directory.
    """
    victim = tmp_path / "victim"
    victim.mkdir()
    target = tmp_path / "state"
    target.symlink_to(victim)
    post_write_review._provision_private_dir(target)
    assert target.is_dir()
    assert not target.is_symlink()
    assert oct(target.stat().st_mode & 0o777) == "0o700"
    assert list(victim.iterdir()) == []


def test_record_surfaced_scenario_creates_private_marker(
    tmp_path, monkeypatch
) -> None:
    """record_surfaced_scenario leaves a 0o600 marker under a 0o700 dir."""
    state_dir = tmp_path / "post-state"
    monkeypatch.setattr(post_write_review, "STATE_DIR", state_dir)
    post_write_review.record_surfaced_scenario("session-1", "local-mutate")
    assert post_write_review.is_scenario_surfaced("session-1", "local-mutate")
    marker_path = post_write_review.resolve_marker_path(
        "session-1", "local-mutate"
    )
    assert oct(marker_path.stat().st_mode & 0o777) == "0o600"
    assert oct(state_dir.stat().st_mode & 0o777) == "0o700"


# find_register_violations: 401(f)/(g)/(d) mechanical checks


@pytest.mark.parametrize(
    "text",
    [
        "# The pointer resolves to a value which the caller must free.",
        "# This test MUST pass on every platform.",
        "# execution runs in which the lock is active.",
        "# The retry budget is non-obvious here.",
        "# leaving no dangling separator behind the join.",
        "# The known_hosts path resolves the same way across every caller.",
    ],
)
def test_find_register_violations_allows_clean_comments(text: str) -> None:
    """A comment that already complies with the 401 register raises nothing."""
    assert post_write_review.find_register_violations(text) == []


def test_find_register_violations_flags_bare_it() -> None:
    """401(f): Post flags a bare pronoun in a comment."""
    bare = "it"
    text = "# " + bare + " does something"
    violations = post_write_review.find_register_violations(text)
    assert any("bare pronoun 'it'" in v for v in violations)


def test_find_register_violations_flags_comma_so() -> None:
    """401(f): a comma-'so' causal connector is a hard violation."""
    text = "# The cache warms, so lookups remain fast."
    violations = post_write_review.find_register_violations(text)
    assert any("comma-'so'" in v for v in violations)


def test_find_register_violations_flags_bare_so_modal() -> None:
    """401(f): a bare 'so' escape-hatch before a modal is a hard violation."""
    text = "# The retry keeps state so it can resume."
    violations = post_write_review.find_register_violations(text)
    assert any("bare escape-hatch 'so'" in v for v in violations)


def test_find_register_violations_flags_bare_so_without_modal() -> None:
    """401(d)/(f): spaced 'so' is banned even when no modal follows."""
    text = "# The hyphenated form is restored so path segments remain covered."
    violations = post_write_review.find_register_violations(text)
    assert any("bare escape-hatch 'so'" in v for v in violations)


def test_find_register_violations_flags_md_bare_so_no_modal() -> None:
    """Markdown prose gets the same spaced-'so' ban via the virtual prefix."""
    text = "The hyphenated form is restored so path segments remain covered."
    violations = post_write_review.find_register_violations(
        text, is_markdown=True
    )
    assert any("bare escape-hatch 'so'" in v for v in violations)


def test_find_register_violations_flags_both_so_shapes_on_one_line() -> None:
    """A comma-'so' clause and a separate bare-'so' modal clause both flag.

    Before the fix, comma-so and bare-so lived in an if/elif pair. A
    line containing a comma-so clause silently swallowed a second,
    independent bare-so-modal clause elsewhere on the same line.
    """
    text = (
        "# The cache warms, so lookups remain fast, and the worker "
        "retries so it can resume."
    )
    violations = post_write_review.find_register_violations(text)
    assert any("comma-'so'" in v for v in violations)
    assert any("bare escape-hatch 'so'" in v for v in violations)


def test_find_register_violations_flags_inline_trailing_it() -> None:
    """Regression for !16: trailing comment still flags bare pronoun."""
    bare = "it"
    text = "x = 1  # " + bare + " does something"
    violations = post_write_review.find_register_violations(text)
    assert any("bare pronoun 'it'" in v for v in violations)


def test_main_flags_bare_it_from_on_disk_file(
    tmp_path, monkeypatch, capsys
) -> None:
    """Post reads the file on disk after Edit, not the new_string snippet alone.

    Regression for !16: a replacement of only the pronoun is invisible in the
    snippet, but the on-disk comment line already contains the marker.
    """
    import io

    bare = "it"
    target = tmp_path / "sample.py"
    target.write_text("result = calc()  # explains " + bare + "\n")
    payload = {
        "tool_name": "Edit",
        "session_id": "s1",
        "tool_input": {
            "file_path": str(target),
            "old_string": "behavior",
            "new_string": bare,
        },
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    post_write_review.main()
    out = capsys.readouterr().out
    assert "bare pronoun 'it'" in out
    assert "VIOLATION" in out


def test_find_register_violations_flags_that_relative_clause() -> None:
    """401(f) Relative Clause Formation: 'that' MUST NOT introduce a clause."""
    text = "# The retry loop reads the cursor that applies to the last page."
    violations = post_write_review.find_register_violations(text)
    assert any("relative clause" in v for v in violations)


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


# parse_frontmatter / load_scenarios: criteria file ingestion (gate-check.py)


def test_parse_frontmatter_reads_external_write_scenario() -> None:
    """A real multi-line-array criteria file parses id, globs, and load list."""
    root = Path(__file__).resolve().parent.parent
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


# find_most_specific_scenario / find_matching_command_scenario: routing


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


NARROW_PATH_GLOB = (
    '    path_glob: ["exact-target.md", "alt-target.md", "*NESTED*"]\n'
)


@pytest.fixture
def specificity_gate_criteria(tmp_path: Path) -> Path:
    """Isolated criteria: one narrow path_glob and one broad *.md glob."""
    criteria = gate_check.CRITERIA_DIR
    references = criteria / "references"
    references.mkdir(parents=True)
    (criteria / "broad-md.md").write_text(
        (
            "---\n"
            "id: broad-md\n"
            "observables:\n"
            '    path_glob: ["*.md", "*.mdx"]\n'
            "load:\n"
            "    - references/broad-load.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (criteria / "narrow.md").write_text(
        (
            "---\n"
            "id: narrow\n"
            "observables:\n"
            f"{NARROW_PATH_GLOB}"
            "load:\n"
            "    - references/narrow-load-a.md\n"
            "    - references/narrow-load-b.md\n"
            "---\n"
        ),
        encoding="utf-8",
    )
    (references / "broad-load.md").write_text("BROAD_LOAD_MARKER\n")
    (references / "narrow-load-a.md").write_text("NARROW_LOAD_A_MARKER\n")
    (references / "narrow-load-b.md").write_text("NARROW_LOAD_B_MARKER\n")
    return tmp_path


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


# enforce_scenario_context_injection: once-per-session semantics


def _run_enforce_injection(session_id, meta, capsys):
    with pytest.raises(SystemExit):
        gate_check.enforce_scenario_context_injection(session_id, meta)
    return json.loads(capsys.readouterr().out)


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


# require_exec_phrase: EXEC_PHRASES detection in the current user turn


def _write_transcript(tmp_path, content: str) -> str:
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"type": "user", "message": {"content": content}}) + "\n"
    )
    return str(transcript)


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


def test_require_exec_phrase_denies_under_cursor_harness(
    monkeypatch, capsys
) -> None:
    """Cursor: absent native signal denies without AskUserQuestion."""
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.cursor/hooks/gate-check.py"
    )
    payload = {"transcript_path": ""}
    with pytest.raises(SystemExit):
        gate_check.require_exec_phrase(payload, "'git push'")
    out = json.loads(capsys.readouterr().out)
    assert out["permission"] == "deny"
    assert "Call AskUserQuestion" not in out["user_message"]
    assert "Do not invoke AskQuestion" in out["user_message"]


# intercept_bash: hard-deny list, external-write allowlist,
# enforce_scenario_context_injection


def _run_intercept_bash(payload, scenarios, capsys):
    with pytest.raises(SystemExit):
        gate_check.intercept_bash(payload, scenarios=scenarios)
    return json.loads(capsys.readouterr().out)


EXTERNAL_WRITE_META = {
    "id": "external-write",
    "command_prefix": ["git "],
    "command_glob": ["git push", "git commit"],
    "readonly_command_glob": ["git status", "git log"],
}


def test_intercept_bash_hard_denies_force_push(capsys) -> None:
    """Git push --force is denied regardless of scenario or exec phrase."""
    payload = {
        "session_id": "s1",
        "tool_input": {"command": "git push --force origin main"},
    }
    out = _run_intercept_bash(payload, [], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (
        "must never run"
        in out["hookSpecificOutput"]["permissionDecisionReason"]
    )


def test_intercept_bash_hard_denies_rm_rf(capsys) -> None:
    """Rm -rf is denied regardless of scenario or exec phrase."""
    payload = {"session_id": "s1", "tool_input": {"command": "rm -rf /tmp/x"}}
    out = _run_intercept_bash(payload, [], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize(
    "command",
    [
        'podman run --rm -v "$PWD:/workdir:Z" -w /workdir image:1 mdl .',
        "podman run -v /srv/a:/a:z image:1",
        "podman run -v /srv/a:/a:ro,Z image:1",
        "podman run -v /srv/a:/a:Z,ro image:1",
        "docker run --volume=/srv/a:/a:z image:1",
        "docker run --volume /srv/a:/a:rw,z image:1",
        "podman run --mount type=bind,src=/a,dst=/a,relabel=private img:1",
        "podman run --mount type=bind,source=/a,target=/a,relabel=shared i:1",
    ],
)
def test_intercept_bash_hard_denies_selinux_relabel_mount(
    command: str, capsys
) -> None:
    """A volume relabel option is denied whatever the scenario or phrase."""
    payload = {"session_id": "s1", "tool_input": {"command": command}}
    out = _run_intercept_bash(payload, [], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "relabel" in out["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        "podman run --rm -v /srv/a:/a:ro image:1",
        'podman run --rm -v "$PWD/README.md:/workdir/README.md:ro" image:1',
        'podman run --rm -v "${REPO_ROOT}/.git:/repo/.git:ro" image:1',
        "podman create -v /srv/a:/a image:1",
        "docker run --volume=./src:/src image:1",
        "docker run --volume ~/data:/data image:1",
        "podman run --mount type=bind,src=/srv/a,dst=/a,ro image:1",
        "podman run --mount=type=bind,source=/a,target=/a image:1",
        "podman run -v/srv/a:/a image:1",
        "podman run -v=/srv/a:/a image:1",
        "podman kube play pod.yaml",
        "podman play kube pod.yaml",
        "podman compose up -d",
        "docker compose run app",
        "docker-compose up",
        "podman-compose up",
    ],
)
def test_intercept_bash_hard_denies_host_bind_mount(
    command: str, capsys
) -> None:
    """A host path mounted into a container is denied whatever the phrase."""
    payload = {"session_id": "s1", "tool_input": {"command": command}}
    out = _run_intercept_bash(payload, [], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "bind mount" in out["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        "git -c core.hooksPath=/tmp/hooks commit -m 'ci: x'",
        "git -c core.hooksPath= commit -m 'ci: x'",
        "git config core.hooksPath /tmp/hooks",
        "git commit --no-verify -m 'ci: x'",
        "git commit -n -m 'ci: x'",
        "git commit -nm 'ci: x'",
        "git -c core.hookspath=/tmp/hooks commit -m 'ci: x'",
        "git -c CORE.HOOKSPATH=/tmp/hooks commit -m 'ci: x'",
        "git --config-env=core.hooksPath=HOOKS commit -m 'ci: x'",
        "GIT_CONFIG_PARAMETERS=\"'core.hooksPath'='/tmp/h'\" git commit -m x",
        "git commit-tree HEAD^{tree} -p HEAD -m 'ci: x'",
        'git -c "core.hooksPath=/tmp/hooks" commit -m x',
        "git -c 'core.hooksPath=/tmp/hooks' commit -m x",
        'git commit -m "fix; retry" --no-verify',
        "git commit -m x --no-verif",
        "git -c x='a|b' commit-tree HEAD^{tree} -m x",
        "echo hi;git commit -n -m x",
        "git add .&&git commit -n -m x",
        "/usr/bin/git commit -n -m x",
        "git commit \\\n  -n -m x",
        "git commit -m x \\\n  --no-verify",
    ],
)
def test_intercept_bash_hard_denies_git_hook_bypass(
    command: str, capsys
) -> None:
    """A swap or a skip of the repository git hooks is denied."""
    payload = {"session_id": "s1", "tool_input": {"command": command}}
    out = _run_intercept_bash(payload, [EXTERNAL_WRITE_META], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "hook" in out["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        "podman run -v data:/var/lib/data image:1",
        "podman run --mount type=volume,src=data,dst=/data image:1",
        "podman create --name lint image:1",
        "podman cp README.md lint:/workdir/README.md",
        "ls -Zd /srv/a",
        "grep -v ':Z' notes.txt",
        "grep -v /srv/a:/a notes.txt",
        "grep -n chcon .githooks/pre-commit",
        "matchpathcon /srv/a",
        "getenforce",
        "sestatus",
    ],
)
def test_intercept_bash_allows_commands_without_host_mount(
    command: str, capsys
) -> None:
    """A named volume, a podman cp copy, and inspection commands pass."""
    payload = {"session_id": "s1", "tool_input": {"command": command}}
    out = _run_intercept_bash(payload, [], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "chcon -t container_file_t -R .git",
        "podman unshare chcon -R -t container_file_t -l s0:c1,c2 /srv/a",
        "sudo restorecon -Rv /srv/a",
        "ls -Z && /usr/bin/chcon -t container_file_t README.md",
        "semanage fcontext -a -t container_file_t '/srv/a(/.*)?'",
        "setfiles -v /etc/selinux/targeted/contexts/files/file_contexts /srv",
        "chcat -- +s0:c1 /srv/a",
        "setsebool -P container_manage_cgroup on",
        "semodule -i local.pp",
        "podman run --security-opt label=disable image:1",
        "docker run --security-opt=label=disable image:1",
        "podman run --security-opt label=type:spc_t image:1",
        "docker run --security-opt=label=type:spc_t image:1",
        "podman run --security-opt type:spc_t image:1",
        'bash -c "chcon -R -t container_file_t /srv/a"',
        "sh -c 'restorecon -R /srv/a'",
        "echo `chcon -t container_file_t /srv/a`",
        "{ chcon -t container_file_t /srv/a; }",
        "if true; then chcon -t container_file_t /srv/a; fi",
    ],
)
def test_intercept_bash_hard_denies_selinux_label_write(
    command: str, capsys
) -> None:
    """A label write, a policy change, or a label disable is denied."""
    payload = {"session_id": "s1", "tool_input": {"command": command}}
    out = _run_intercept_bash(payload, [], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "SELinux" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_intercept_bash_allows_git_commit_message_with_dash_n(capsys) -> None:
    """A commit message which contains -n is not a hook skip."""
    payload = {
        "session_id": "s1",
        "tool_input": {"command": "git commit -m 'docs: explain -n usage'"},
    }
    out = _run_intercept_bash(payload, [EXTERNAL_WRITE_META], capsys)
    assert "hook" not in out["hookSpecificOutput"].get(
        "permissionDecisionReason", ""
    )


def test_intercept_bash_allows_readonly_git_without_exec_phrase(capsys) -> None:
    """A readonly_command_glob entry needs no exec phrase."""
    payload = {"session_id": "s1", "tool_input": {"command": "git status"}}
    out = _run_intercept_bash(payload, [EXTERNAL_WRITE_META], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_intercept_bash_denies_git_push_without_exec_phrase(capsys) -> None:
    """Allowlisted write with no exec phrase denies via require_exec_phrase."""
    payload = {
        "session_id": "s1",
        "transcript_path": "",
        "tool_input": {"command": "git push origin main"},
    }
    out = _run_intercept_bash(payload, [EXTERNAL_WRITE_META], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "git push" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_intercept_bash_allows_git_push_after_exec_phrase_and_retry(
    tmp_path, capsys
) -> None:
    """Phrase present: injection denies once, then a retry is allowed."""
    payload = {
        "session_id": "s1",
        "transcript_path": _write_transcript(
            tmp_path, "Approve running git push now"
        ),
        "tool_input": {"command": "git push origin main"},
    }
    first = _run_intercept_bash(payload, [EXTERNAL_WRITE_META], capsys)
    assert first["hookSpecificOutput"]["permissionDecision"] == "deny"
    second = _run_intercept_bash(payload, [EXTERNAL_WRITE_META], capsys)
    assert second["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_intercept_bash_allows_when_no_scenario_matches(capsys) -> None:
    """An unrelated command with no matching scenario passes through."""
    payload = {"session_id": "s1", "tool_input": {"command": "ls -la"}}
    out = _run_intercept_bash(payload, [EXTERNAL_WRITE_META], capsys)
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"


# normalize_payload / is_cursor_mcp_external_write: Claude/Cursor field mapping


def test_normalize_payload_maps_cursor_field_aliases() -> None:
    """Cursor camelCase arguments normalize onto Claude field names."""
    raw = {
        "toolName": "shell_execute",
        "conversationId": "conv-1",
        "arguments": {"path": "/tmp/x.py", "contents": "print(1)"},
        "command": "ls",
    }
    normalized = gate_check.normalize_payload(raw)
    assert normalized["tool_name"] == "shell_execute"
    assert normalized["session_id"] == "conv-1"
    assert normalized["tool_input"]["file_path"] == "/tmp/x.py"
    assert normalized["tool_input"]["content"] == "print(1)"
    assert normalized["tool_input"]["command"] == "ls"


def test_normalize_payload_prefers_claude_native_fields() -> None:
    """Claude's native field names pass through unchanged."""
    raw = {
        "tool_name": "Edit",
        "session_id": "s1",
        "tool_input": {"file_path": "/tmp/y.py"},
    }
    normalized = gate_check.normalize_payload(raw)
    assert normalized["tool_name"] == "Edit"
    assert normalized["session_id"] == "s1"
    assert normalized["tool_input"]["file_path"] == "/tmp/y.py"


def test_is_cursor_mcp_external_write_requires_cursor_harness(
    monkeypatch,
) -> None:
    """The MCP-write marker match only applies under the Cursor adapter."""
    assert not gate_check.is_cursor_mcp_external_write(
        "mcp__github__create_pull_request"
    )
    monkeypatch.setattr(
        gate_check, "__file__", "/tmp/home/.cursor/hooks/gate-check.py"
    )
    assert gate_check.is_cursor_mcp_external_write(
        "mcp__github__create_pull_request"
    )
    assert not gate_check.is_cursor_mcp_external_write(
        "mcp__github__get_pull_request"
    )


# NOTEBOOK_GLOBS: .ipynb denial must land before any disk write is attempted


def test_intercept_edit_write_denies_ipynb_and_leaves_no_file_on_disk(
    tmp_path, capsys
) -> None:
    """notebook.md is a hard policy: deny fires before the target ever exists.

    A PreToolUse deny means the harness never invokes the underlying
    Edit/Write call. The target path therefore remains absent. Moving the
    notebook check to PostToolUse would leave a dirty file on disk before
    any content review could run.
    """
    target = tmp_path / "analysis.ipynb"
    payload = {
        "session_id": "s1",
        "tool_input": {"file_path": str(target), "content": "{}"},
    }
    with pytest.raises(SystemExit):
        gate_check.intercept_edit_write(payload, scenarios=[])
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "notebook" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert not target.exists()


# PreToolUse vs PostToolUse labeling:
# enforce_scenario_context_injection denies once and allows a retry
# only while gate-check.py remains PreToolUse. PostToolUse lets writes land.


def test_gate_check_deny_and_allow_remain_pretooluse(capsys) -> None:
    """gate-check.py decisions must never contain a PostToolUse event name."""
    with pytest.raises(SystemExit):
        gate_check.emit_deny("reason")
    deny_out = json.loads(capsys.readouterr().out)
    assert deny_out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"

    with pytest.raises(SystemExit):
        gate_check.emit_allow()
    allow_out = json.loads(capsys.readouterr().out)
    assert allow_out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"


def test_post_write_review_emit_remains_posttooluse(capsys) -> None:
    """The counterpart reviewer must remain labeled PostToolUse, never Pre."""
    post_write_review.emit("finding")
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"


def test_emit_deduplicates_identical_content_within_a_session(capsys) -> None:
    """A repeat additionalContext string in one session prints only once."""
    post_write_review.emit("same finding", session_id="s1")
    first = capsys.readouterr().out
    post_write_review.emit("same finding", session_id="s1")
    second = capsys.readouterr().out
    assert first != ""
    assert second == ""


def test_emit_does_not_dedupe_across_sessions(capsys) -> None:
    """The fingerprint is scoped per session_id, not shared globally."""
    post_write_review.emit("same finding", session_id="s1")
    capsys.readouterr()
    post_write_review.emit("same finding", session_id="s2")
    assert capsys.readouterr().out != ""


# MARKDOWN_GLOBS (post-write-review.py): markdown prose runs through the
# same mechanical 401 register scan as source comments, via a virtual
# marker prefix, outside frontmatter and fenced code.


def _run_main_and_capture(payload, monkeypatch) -> str:
    import contextlib
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        post_write_review.main()
    return buf.getvalue()


def _edit_payload(target, new_string: str) -> dict:
    return {
        "tool_name": "Edit",
        "session_id": "s1",
        "tool_input": {
            "file_path": str(target),
            "old_string": "x",
            "new_string": new_string,
        },
    }


def test_main_flags_bare_pronoun_in_markdown_prose(
    tmp_path, monkeypatch
) -> None:
    """A bare-pronoun violation in ordinary .md prose is now caught."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text("Retrying " + bare + " fixes the flaky case.\n")
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" in out


def test_main_flags_bare_pronoun_in_markdown_heading(
    tmp_path, monkeypatch
) -> None:
    """A markdown heading is prose too, and is scanned like any other line."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text("# Retrying " + bare + " fixes the flaky case\n")
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" in out


def test_main_skips_markdown_frontmatter(tmp_path, monkeypatch) -> None:
    """YAML frontmatter is not prose and remains outside the register scan."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text(
        "---\n" + "id: " + bare + "\n" + "---\n" + "Body text is clean here.\n"
    )
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" not in out


def test_main_skips_markdown_fenced_code(tmp_path, monkeypatch) -> None:
    """A fenced code sample is excluded from the register scan as non-prose."""
    bare = "it"
    target = tmp_path / "notes.md"
    target.write_text(
        "Body text is clean here.\n\n"
        "```python\n"
        "x = " + bare + "  # " + bare + " does something\n"
        "```\n"
    )
    out = _run_main_and_capture(_edit_payload(target, bare), monkeypatch)
    assert "bare pronoun 'it'" not in out


# Conversational output never reaches PostToolUse: a plain reply lacks
# an Edit/Write tool call for this hook to scan.


def test_main_ignores_non_write_tool_calls(monkeypatch, capsys) -> None:
    """A non-Edit/Write tool_name, such as a dialogue-only tool, is a no-op."""
    import io

    payload = {
        "tool_name": "AskUserQuestion",
        "session_id": "s1",
        "tool_input": {"file_path": "/tmp/should-not-matter.md"},
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    post_write_review.main()
    assert capsys.readouterr().out == ""
