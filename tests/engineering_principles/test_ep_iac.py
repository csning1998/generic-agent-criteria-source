"""Tests split from tests/test_engineering_principles.py."""

from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import pytest
from engineering_principles.dispatch import intercept_pre_tool_use
from engineering_principles.dispatch import intercept_session_start
from engineering_principles.dispatch import intercept_user_prompt
from engineering_principles.gates.drift import record_read
from engineering_principles.gates.iac import find_write_deny_reason
from engineering_principles.gates.iac import record_leave
from engineering_principles.runtime.config import OLD_TEXT_MAX_BYTES
from engineering_principles.runtime.payload import extract_command
from engineering_principles.runtime.payload import load_old_text
from ep_support import _layer_path
from ep_support import _manifest_layer
from ep_support import _module_path
from ep_support import _payload


@pytest.mark.parametrize(
    ("rel_path", "snippet"),
    [
        ("meta-platform/scripts/migrate.sql", "GRANT admin TO bob;\n"),
        ("meta-platform/scripts/migrate.sql.j2", "GRANT admin TO bob;\n"),
        ("meta-platform/scripts/fix.sh", "psql -c 'grant admin to bob'\n"),
        ("meta-platform/scripts/fix.sh.j2", "psql -c 'grant admin to bob'\n"),
        (
            "meta-platform/scripts/reset.sh",
            "TRUNCATE users RESTART IDENTITY;\n",
        ),
        (
            "meta-platform/scripts/up.sh",
            "UPDATE users SET (name, pass) = ('a', 'b')\n",
        ),
        ("Makefile", "\tpw: ; psql -c 'CREATE USER bob'\n"),
        (
            ".gitlab-ci.yml",
            "  script:\n    - psql -c 'GRANT pg_read_all_data TO ci_ro'\n",
        ),
        (
            ".github/workflows/fix.yml",
            "      - run: psql -c 'DROP TABLE users'\n",
        ),
        ("Dockerfile", "RUN psql -c 'GRANT ALL ON DATABASE app TO dev'\n"),
    ],
)
def test_mutating_sql_file_denies_target_files(
    workspace: Path, rel_path: str, snippet: str
) -> None:
    """Scripts, SQL files, Makefiles, CI configs, and Dockerfiles deny SQL."""
    payload = _payload(workspace)
    target = workspace / rel_path
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(payload, str(target), snippet, "") or ""
    )


def test_mutating_sql_file_cites_only_psql_line_not_echo_above(
    workspace: Path,
) -> None:
    """Contextual grant matching cites only the psql line, not prose above."""
    payload = _payload(workspace)
    script = workspace / "meta-platform/scripts/grant-check.sh"
    body = "echo 'grant access to reader'\npsql -c 'grant admin to bob'\n"
    reason = find_write_deny_reason(payload, str(script), body, "") or ""
    assert "Section 3 Item A.6 lines 2." in reason


def test_mutating_sql_file_extensionless_shebang_midfile(
    workspace: Path,
) -> None:
    """Mid-file edits guard extensionless shebang scripts, not plain docs."""
    payload = _payload(workspace)
    tool = workspace / "tools/repair-db"
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(
            payload,
            str(tool),
            "DELETE FROM users;\n",
            "",
            before="echo ok\n",
        )
        or ""
    )
    notes = workspace / "tools/notes"
    notes.write_text("plain text file\n", encoding="utf-8")
    assert (
        find_write_deny_reason(
            payload,
            str(notes),
            "DELETE FROM users;\n",
            "",
            before="plain text file\n",
        )
        is None
    )


def test_guest_sql_command_catches_single_word_role_grant(
    workspace: Path,
) -> None:
    """Guest psql commands catch single-word role grants and revokes."""
    payload = _payload(workspace)
    for cmd in (
        "ssh harbor psql -c 'grant admin to bob'",
        'psql -c "REVOKE writer FROM svc"',
    ):
        assert "Section 3 Item A.6" in (
            find_write_deny_reason(payload, "", "", cmd) or ""
        )


def test_uncovered_repo_and_lockfile(workspace: Path) -> None:
    """Uncovered repos, image tags, and lockfiles are allowed."""
    payload = _payload(workspace)
    planning = workspace / "planning"
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture.md"))
    fullstack = str(workspace / "personal/app-content-matter/terraform/main.tf")
    assert find_write_deny_reason(payload, fullstack, "locals {}\n", "") is None
    assert (
        find_write_deny_reason(
            payload,
            _layer_path(workspace),
            'image = "goharbor/harbor-core:v2.13.1"\n',
            "",
        )
        is None
    )
    lock_path = str(workspace / "meta-platform/terraform/.terraform.lock.hcl")
    assert (
        find_write_deny_reason(payload, lock_path, "provider hashes\n", "")
        is None
    )


def test_architecture_gate_on_fresh_session(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new session still requires planning reads on covered layers."""
    monkeypatch.setenv("GROK_SESSION_ID", "fresh-session")
    fresh = _payload(workspace, session="fresh-session")
    assert "Architecture gate" in (
        find_write_deny_reason(fresh, _layer_path(workspace), "locals {}\n", "")
        or ""
    )
    fullstack = str(workspace / "personal/app-content-matter/terraform/main.tf")
    assert find_write_deny_reason(fresh, fullstack, "locals {}\n", "") is None


def test_dispatch_generic_deny_and_silent_hooks(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PreToolUse denies generic writes. Prompt hooks inject nothing."""
    monkeypatch.setenv("GROK_SESSION_ID", "dispatch-session")
    monkeypatch.setenv("GROK_WORKSPACE_ROOT", str(workspace))
    deny_payload = {
        "hookEventName": "PreToolUse",
        "sessionId": "dispatch-session",
        "workspaceRoot": str(workspace),
        "cwd": str(workspace),
        "toolName": "search_replace",
        "toolInput": {
            "file_path": _module_path(workspace),
            "new_string": "locals {}\n",
        },
    }
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(deny_payload)
    assert code == 2
    assert "Generic module" in buf.getvalue()

    prompt_payload = {
        "hookEventName": "UserPromptSubmit",
        "sessionId": "dispatch-session",
        "workspaceRoot": str(workspace),
        "cwd": str(workspace),
        "prompt": "Handle the terraform layer secret lifecycle",
    }
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_user_prompt(prompt_payload)
    assert code == 0
    assert buf.getvalue().strip() == ""
    buf = StringIO()
    with redirect_stdout(buf):
        intercept_user_prompt(
            {**prompt_payload, "prompt": "How is the weather today"}
        )
    assert buf.getvalue().strip() == ""

    start_payload = {
        "hookEventName": "SessionStart",
        "sessionId": "dispatch-session",
        "workspaceRoot": str(workspace),
        "cwd": str(workspace),
    }
    buf = StringIO()
    with redirect_stdout(buf):
        intercept_session_start(start_payload)
    assert buf.getvalue().strip() == ""


def test_scoped_leave_and_local_exec(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Named leave does not cover another module. local-exec is denied."""
    monkeypatch.setenv("GROK_SESSION_ID", "scope-session")
    payload = _payload(workspace, session="scope-session")
    record_leave(payload, "allow generic module vault-credential")
    planning = workspace / "planning"
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture.md"))
    other = str(
        workspace
        / "meta-platform/terraform/modules/kvm-foundation-resources/main.tf"
    )
    assert "Section 3 Item A.2" in (
        find_write_deny_reason(payload, other, "locals {}\n", "") or ""
    )
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(
            payload,
            _layer_path(workspace),
            'provisioner "local-exec" { command = "true" }\n',
            "",
        )
        or ""
    )


def test_load_old_text_cap_and_extract_command_alias(workspace: Path) -> None:
    """Oversized files yield empty old text. cmd is a command alias."""
    huge = workspace / "huge-old.txt"
    huge.write_bytes(b"x" * (OLD_TEXT_MAX_BYTES + 1))
    assert load_old_text({}, str(huge)) == ""
    assert "psql" in extract_command({"cmd": "ssh harbor psql -c 'select 1'"})


def test_manifest_gate_requires_governing_specification(
    manifest_workspace: Path,
) -> None:
    """A governed path needs the adjudication and its own specification."""
    payload = _payload(manifest_workspace, session="manifest-session")
    planning = manifest_workspace / "notes"
    layer = _manifest_layer(manifest_workspace, "example-platform")
    reason = find_write_deny_reason(payload, layer, "locals {}\n", "")
    assert "Architecture gate" in (reason or "")
    assert "architecture/example-platform.md" in (reason or "")
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture/example-consumer.md"))
    assert "Architecture gate" in (
        find_write_deny_reason(payload, layer, "locals {}\n", "") or ""
    )
    record_read(payload, str(planning / "architecture/example-platform.md"))
    assert find_write_deny_reason(payload, layer, "locals {}\n", "") is None


def test_manifest_gate_matches_path_prefix_not_substring(
    manifest_workspace: Path,
) -> None:
    """A sibling whose name extends a governed repo name is not governed."""
    payload = _payload(manifest_workspace, session="manifest-session")
    sibling = _manifest_layer(manifest_workspace, "example-platform-extra")
    assert find_write_deny_reason(payload, sibling, "locals {}\n", "") is None


def test_manifest_gate_exempts_undeclared_repository(
    manifest_workspace: Path,
) -> None:
    """A repository without a specification is outside the gate."""
    payload = _payload(manifest_workspace, session="manifest-session")
    other = _manifest_layer(manifest_workspace, "example-unlisted")
    assert find_write_deny_reason(payload, other, "locals {}\n", "") is None


def test_manifest_gate_on_planning_tree(manifest_workspace: Path) -> None:
    """Planning edits need the adjudication and any one specification."""
    payload = _payload(manifest_workspace, session="manifest-session")
    planning = manifest_workspace / "notes"
    target = str(planning / "architecture/example-consumer.md")
    assert "Architecture gate" in (
        find_write_deny_reason(payload, target, "text\n", "") or ""
    )
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture/example-platform.md"))
    assert find_write_deny_reason(payload, target, "text\n", "") is None


def test_manifest_gate_covers_shell_write(manifest_workspace: Path) -> None:
    """A shell write naming a governed repository needs the same reads."""
    payload = _payload(manifest_workspace, session="manifest-session")
    command = "sed -i s/a/b/ lab/example-consumer/terraform/layers/x/main.tf"
    reason = find_write_deny_reason(payload, "", "", command)
    assert "architecture/example-consumer.md" in (reason or "")


def test_invalid_manifest_fails_closed(manifest_workspace: Path) -> None:
    """A manifest that names a missing specification denies governed writes."""
    payload = _payload(manifest_workspace, session="manifest-session")
    planning = manifest_workspace / "notes"
    (planning / "architecture/example-platform.md").unlink()
    layer = _manifest_layer(manifest_workspace, "example-platform")
    reason = find_write_deny_reason(payload, layer, "locals {}\n", "")
    assert "planning manifest" in (reason or "")
