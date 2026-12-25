"""Unit tests for the SELinux and container runtime PreToolUse gate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from engineering_principles.dispatch import intercept_pre_tool_use
from engineering_principles.gates.selinux import find_selinux_deny_reason
from engineering_principles.gates.selinux import is_selinux_governed_file


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/repo/.githooks/pre-commit", True),
        ("/repo/.githooks/commit-msg", True),
        ("/repo/tools/ado-agent/compose.yaml", True),
        ("/repo/compose.yml", True),
        ("/repo/tools/ci/Containerfile", True),
        ("/repo/Dockerfile", True),
        ("/repo/quadlet/app.container", True),
        ("/repo/README.md", False),
        ("/repo/tests/test_selinux_gate.py", False),
        ("/repo/main.go", False),
    ],
)
def test_is_selinux_governed_file(path: str, expected: bool) -> None:
    """Verify governed container and hook file path matching."""
    assert is_selinux_governed_file(path) is expected


@pytest.mark.parametrize(
    ("command", "expected_section"),
    [
        ("podman run --rm -v /repo:/work:ro,Z img yamllint .", "§ 4.3"),
        ("podman run --rm -v /repo:/work:z img yamllint .", "§ 4.3"),
        (
            "podman run --rm --mount "
            "type=bind,src=/a,dst=/b,relabel=shared img",
            "§ 4.3",
        ),
        ("chcon -t container_file_t -R /repo/.git", "§ 4.7"),
        ("sudo restorecon -RFv /repo", "§ 4.7"),
        (
            "sudo semanage fcontext -a -t container_file_t '/repo(/.*)?'",
            "§ 4.7",
        ),
        ("podman run --rm --security-opt label=type:spc_t img", "§ 4.7"),
        ("podman run --rm --security-opt label=disable img", "§ 4.7"),
        ("podman run --rm -v /repo/.git:/repo/.git:ro img", "§ 4.6"),
        ("podman run --rm --mount type=bind,src=/repo,dst=/work img", "§ 4.6"),
        ("semodule -i /tmp/custom.pp", "§ 4.7"),
        ("sudo semodule -r custom_mod", "§ 4.7"),
        ("semodule -d custom_mod", "§ 4.7"),
        ("grep foo bar && chcon -t container_file_t /tmp/x", "§ 4.7"),
        ("grep foo bar; semodule -i /tmp/custom.pp", "§ 4.7"),
        ("podman run --rm -v /a:/b:z img grep foo", "§ 4.3"),
        (
            'podman run --rm -v "${REPO_ROOT}/.git":/repo/.git:ro,z img',
            "§ 4.3",
        ),
        (
            'podman run --rm -v "${REPO_ROOT}/.git":/repo/.git:ro img',
            "§ 4.6",
        ),
        ("grep foo bar & chcon -t container_file_t /tmp/x", "§ 4.7"),
        ("grep foo bar |& chcon -t container_file_t /tmp/x", "§ 4.7"),
        ("grep foo <(chcon -t container_file_t /tmp/x)", "§ 4.7"),
        ("grep foo >(chcon -t container_file_t /tmp/x)", "§ 4.7"),
    ],
)
def test_command_denials(command: str, expected_section: str) -> None:
    """Block prohibited SELinux relabels, state writes, and bind mounts."""
    reason = find_selinux_deny_reason("", "", command)
    assert reason is not None
    assert expected_section in reason


@pytest.mark.parametrize(
    "command",
    [
        "ls -lZ /repo/.git",
        "podman run --rm -v ado_agent_work:/azp/_work img",
        "git status -sb",
        "semodule -l",
        "semodule -l | grep custom",
        "semodule --list-modules",
        "git -C /repo grep -n semodule",
        'git -C /repo grep -n -E "foo|semodule"',
        'grep -iE ":z|:Z|relabel=|chcon" README.md',
        'rg -n "ansible_shell|semodule" tests/',
        'rg -n "relabel=" .',
        "grep foo bar 2>&1",
        "grep foo bar >&2",
        "grep foo bar &> /dev/null",
    ],
)
def test_command_allows(command: str) -> None:
    """Allow read-only inspection and named volume mounts."""
    assert find_selinux_deny_reason("", "", command) is None


@pytest.mark.parametrize(
    ("path", "content", "expected_section"),
    [
        (
            "/repo/.githooks/commit-msg",
            'podman run --rm -v "${REPO_ROOT}/.git:/repo/.git:ro,z" img',
            "§ 4.3",
        ),
        (
            "/repo/.githooks/pre-commit",
            "podman run --rm --security-opt label=type:spc_t img",
            "§ 4.7",
        ),
        (
            "/repo/.githooks/pre-commit",
            'chcon -t container_file_t -R "${REPO_ROOT}/.git"',
            "§ 4.7",
        ),
        (
            "/repo/compose.yaml",
            "    volumes:\n      - ./data:/data:Z\n",
            "§ 4.3",
        ),
        (
            "/repo/compose.yaml",
            "    volumes:\n      - ./data:/data:Z # inline comment\n",
            "§ 4.3",
        ),
        (
            "/repo/app.container",
            "Volume=/host:/dest:Z\n",
            "§ 4.3",
        ),
        (
            "/repo/app.container",
            "SecurityLabelDisable=true\n",
            "§ 4.7",
        ),
    ],
)
def test_governed_file_denials(
    path: str, content: str, expected_section: str
) -> None:
    """Block prohibited SELinux flags and commands in governed files."""
    reason = find_selinux_deny_reason(path, content, "")
    assert reason is not None
    assert expected_section in reason


def test_governed_file_allows_compliant_hook_and_docs() -> None:
    """Allow pure :ro mounts in hooks and SELinux terms in markdown docs."""
    compliant_hook = (
        'podman run --rm -v "${REPO_ROOT}/.git":/repo/.git:ro img protect'
    )
    assert (
        find_selinux_deny_reason(
            "/repo/.githooks/pre-commit", compliant_hook, ""
        )
        is None
    )
    assert (
        find_selinux_deny_reason(
            "/repo/README.md",
            "Do not use :z, :Z, chcon, or --security-opt label=type:spc_t.",
            "",
        )
        is None
    )


def test_intercept_pre_tool_use_antigravity_denies_spc_t(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Confirm Antigravity PreToolUse returns deny JSON with exit code 0."""
    payload = {
        "conversationId": "conv-selinux-test",
        "workspacePaths": [str(tmp_path)],
        "tool_name": "run_command",
        "tool_input": {
            "CommandLine": "podman run --rm --security-opt label=type:spc_t img"
        },
    }
    rc = intercept_pre_tool_use(payload)
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["decision"] == "deny"
    assert "61-container-runtime-and-selinux.md" in out["reason"]
