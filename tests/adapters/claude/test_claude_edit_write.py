"""Tests split from tests/test_claude_hooks.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from claude_support import HOOK_SCRIPT_WITH_BIND_MOUNT
from claude_support import _run_intercept_edit_write
from claude_support import gate_check
from claude_support import post_write_review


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
