"""Tests split from tests/test_claude_hooks.py."""

from __future__ import annotations

import json

import pytest
from claude_support import EXTERNAL_WRITE_META
from claude_support import _run_intercept_bash
from claude_support import _write_transcript
from claude_support import gate_check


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
