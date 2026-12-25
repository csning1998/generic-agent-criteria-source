"""Red-Green tests for IaC TDD gates and Ansible shell path scoping."""

from __future__ import annotations

from pathlib import Path

import pytest
from engineering_principles.gates.iac import find_ansible_shell_reason
from engineering_principles.runtime.config import LINTER_CMD_RE
from engineering_principles.runtime.config import TEST_RUNNER_CMD_RE
from engineering_principles.tdd.paths import is_tdd_production_path


@pytest.mark.parametrize(
    ("path", "content", "should_deny"),
    [
        (
            "/repo/ansible/roles/demo/tests/test_demo.py",
            "task = {'ansible.builtin.command': 'id'}\n",
            False,
        ),
        (
            "/repo/ansible/roles/demo/tasks/main.yaml",
            "- name: run\n  ansible.builtin.command: id\n",
            True,
        ),
        (
            "/repo/ansible/roles/demo/tasks/main.yml",
            "- name: run\n  ansible.builtin.shell: echo hi\n",
            True,
        ),
        (
            "/repo/ansible/roles/demo/templates/task.j2",
            "ansible.builtin.command: id\n",
            True,
        ),
    ],
)
def test_find_ansible_shell_reason_scopes_to_yaml_and_jinja(
    path: str, content: str, should_deny: bool
) -> None:
    """Restrict ANSIBLE_SHELL_RE enforcement to YAML and Jinja task files."""
    reason = find_ansible_shell_reason(path, content, "")
    assert (reason is not None) is should_deny


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("tofu test", True),
        ("tofu -chdir=terraform/modules/foo test", True),
        ("ansible-playbook tests/test_role.yaml", True),
        ("ansible-playbook ansible/roles/demo/tests/test_demo.yml", True),
        (
            "ansible-playbook -i localhost, -c local tests/verify.yml",
            True,
        ),
        ("ansible-playbook site.yml", False),
    ],
)
def test_test_runner_cmd_re_matches_iac_tests(
    command: str, expected: bool
) -> None:
    """Recognize tofu test and Ansible tests/ playbooks as test runners."""
    assert (TEST_RUNNER_CMD_RE.search(command) is not None) is expected


@pytest.mark.parametrize(
    "command",
    [
        "yamllint .",
        "ansible-lint ansible/roles/demo",
        "tofu fmt -check -recursive",
        "tofu -chdir=terraform/layers/app validate",
    ],
)
def test_linter_cmd_re_matches_iac_linters(command: str) -> None:
    """Recognize yamllint, ansible-lint, and tofu fmt/validate as linters."""
    assert LINTER_CMD_RE.search(command) is not None


@pytest.mark.parametrize(
    ("rel_path", "expected"),
    [
        ("terraform/layers/app/main.tf", True),
        ("terraform/modules/net/locals.tofu", True),
        ("terraform/environments/env.hcl", True),
        ("ansible/roles/demo/tasks/main.yaml", True),
        ("ansible/roles/demo/handlers/main.yml", True),
        ("ansible/roles/demo/templates/cfg.j2", True),
        ("terraform/modules/net/tests/basic.tftest.hcl", False),
        ("terraform/modules/net/basic.tftest.hcl", False),
        ("terraform/layers/app/.terraform/providers/x.hcl", False),
        ("terraform/layers/app/.terraform.lock.hcl", False),
        ("ansible/roles/demo/tests/test_demo.yaml", False),
        ("ansible/inventory/hosts.yml", False),
        (".gitlab-ci.yml", False),
        (".yamllint.yml", False),
        ("ansible/.yamllint.yml", False),
        ("main.yaml", False),
        ("notes.hcl", False),
    ],
)
def test_is_tdd_production_path_classifies_iac_targets(
    tmp_path: Path, rel_path: str, expected: bool
) -> None:
    """Classify IaC production files while excluding tests and metadata."""
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# fixture\n", encoding="utf-8")
    assert is_tdd_production_path(str(target), tmp_path) is expected


@pytest.mark.parametrize(
    ("parent_name", "rel_path", "expected"),
    [
        ("terraform", "config.hcl", False),
        ("ansible", "plain.yaml", False),
        ("inventory", "ansible/roles/demo/tasks/main.yaml", True),
        (".terraform", "terraform/layers/app/main.tf", True),
    ],
)
def test_is_tdd_production_path_ignores_parent_directory_names(
    tmp_path: Path, parent_name: str, rel_path: str, expected: bool
) -> None:
    """Evaluate IaC classification relative to workspace root, not parents."""
    workspace = tmp_path / parent_name / "workspace"
    target = workspace / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# fixture\n", encoding="utf-8")
    assert is_tdd_production_path(str(target), workspace) is expected
