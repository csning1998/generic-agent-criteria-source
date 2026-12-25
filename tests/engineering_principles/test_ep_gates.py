"""Tests split from tests/test_engineering_principles.py."""

from __future__ import annotations

from pathlib import Path

from engineering_principles.gates.drift import record_read
from engineering_principles.gates.iac import find_write_deny_reason
from engineering_principles.gates.iac import record_leave
from ep_support import _layer_path
from ep_support import _module_path
from ep_support import _payload


def test_generic_module_denied_without_leave(workspace: Path) -> None:
    """Shared modules need owner leave before a write."""
    payload = _payload(workspace)
    reason = find_write_deny_reason(
        payload, _module_path(workspace), "variable x {}", ""
    )
    assert reason is not None
    assert "Generic module" in reason


def test_generic_leave_still_blocks_product_and_vault(
    workspace: Path,
) -> None:
    """Leave does not permit product names or vault.production."""
    payload = _payload(workspace)
    record_leave(payload, "allow generic module")
    module_path = _module_path(workspace)
    product_reason = (
        find_write_deny_reason(
            payload, module_path, 'name = "harbor-origin/frontend"\n', ""
        )
        or ""
    )
    assert "cannot name a product" in product_reason
    assert "Section 3 Item A.5" in product_reason
    vault_reason = (
        find_write_deny_reason(
            payload, module_path, "provider = vault.production\n", ""
        )
        or ""
    )
    assert "vault.production" in vault_reason
    assert "Section 3 Item A.4" in vault_reason
    tautological_reason = (
        find_write_deny_reason(
            payload,
            module_path,
            "providers = { vault = vault }\n",
            "",
        )
        or ""
    )
    assert "Tautological" in tautological_reason
    assert "Section 3 Item A.4" in tautological_reason


def test_generic_write_needs_architecture_then_allows(
    workspace: Path,
) -> None:
    """A clean generic write still needs planning reads first."""
    payload = _payload(workspace)
    record_leave(payload, "allow generic module")
    module_path = _module_path(workspace)
    body = 'resource "vault_kv_secret_v2" "this" {}\n'
    assert "Architecture gate" in (
        find_write_deny_reason(payload, module_path, body, "") or ""
    )
    planning = workspace / "planning"
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture.md"))
    assert find_write_deny_reason(payload, module_path, body, "") is None


def test_consumer_secret_and_mint_layer(workspace: Path) -> None:
    """Consumer layers cannot mint. Mint layers may call vault-credential."""
    payload = _payload(workspace)
    planning = workspace / "planning"
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture.md"))
    layer_path = _layer_path(workspace)
    mint_path = str(
        workspace
        / "meta-platform/terraform/layers/foundation-vault-bastion/main.tf"
    )
    assert "Secret ownership" in (
        find_write_deny_reason(
            payload, layer_path, 'resource "random_password" "db" {}\n', ""
        )
        or ""
    )
    assert "Secret ownership" in (
        find_write_deny_reason(
            payload,
            layer_path,
            'source = "../../modules/vault-provisioning/vault-credential"\n',
            "",
        )
        or ""
    )
    assert (
        find_write_deny_reason(
            payload,
            mint_path,
            'source = "../../modules/vault-provisioning/vault-credential"\n',
            "",
        )
        is None
    )


def test_guest_debug_and_readonly_commands(workspace: Path) -> None:
    """Read-only guest psql is allowed. Mutating SQL needs leave."""
    payload = _payload(workspace)
    sql = "ssh harbor psql -c 'ALTER USER postgres PASSWORD foo'"
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(payload, "", "", sql) or ""
    )
    assert (
        find_write_deny_reason(payload, "", "", "rg -n psql ansible/roles")
        is None
    )
    assert (
        find_write_deny_reason(
            payload, "", "", "git commit -m 'document ALTER USER flow'"
        )
        is None
    )
    assert (
        find_write_deny_reason(payload, "", "", "ssh dbhost psql -c 'select 1'")
        is None
    )
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(
            payload, "", "", "psql -c 'ALTER USER postgres PASSWORD foo'"
        )
        or ""
    )
    record_leave(payload, "allow guest sql")
    assert find_write_deny_reason(payload, "", "", sql) is None


def test_legacy_harbor_origin_name_gate(workspace: Path) -> None:
    """New bootstrapper paths are denied. harbor-origin trees remain allowed."""
    payload = _payload(workspace)
    planning = workspace / "planning"
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture.md"))
    origin_layer = (
        workspace
        / "meta-platform/terraform/layers/platform-harbor-origin-frontend"
    )
    origin_layer.mkdir(parents=True)
    new_bootstrapper = str(
        workspace
        / "meta-platform/terraform/layers/new-harbor-bootstrapper/main.tf"
    )
    new_origin = str(
        workspace / "meta-platform/terraform/layers/new-harbor-origin/main.tf"
    )
    name_reason = (
        find_write_deny_reason(payload, new_bootstrapper, "locals {}\n", "")
        or ""
    )
    assert "Name gate" in name_reason
    assert "Section 3 Item A.5" in name_reason
    assert (
        find_write_deny_reason(
            payload, str(origin_layer / "data.tf"), "locals {}\n", ""
        )
        is None
    )
    assert (
        find_write_deny_reason(payload, new_origin, "locals {}\n", "") is None
    )


def test_ansible_and_iac_sql(workspace: Path) -> None:
    """New Ansible shell without idempotence and IaC psql are denied."""
    payload = _payload(workspace)
    planning = workspace / "planning"
    record_read(payload, str(planning / "decisions.md"))
    record_read(payload, str(planning / "architecture.md"))
    play = (
        workspace
        / "meta-platform/ansible/roles/platform_harbor/tasks/keep.yaml"
    )
    play.parent.mkdir(parents=True, exist_ok=True)
    existing = "- name: already present\n  ansible.builtin.shell: echo hi\n"
    play.write_text(existing, encoding="utf-8")
    assert (
        find_write_deny_reason(
            payload,
            str(play),
            existing + "- name: comment only\n  debug: msg=x\n",
            "",
            before=existing,
        )
        is None
    )
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(
            payload,
            str(play),
            existing + "- ansible.builtin.shell: wipe\n",
            "",
            before=existing,
        )
        or ""
    )
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(
            payload,
            str(
                workspace / "meta-platform/ansible/roles/platform_harbor/tasks/"
                "C-deploy.yaml"
            ),
            "- ansible.builtin.shell: psql -c 'select 1'\n",
            "",
        )
        or ""
    )
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(
            payload,
            _layer_path(workspace),
            'locals { cmd = "ssh dbhost psql -c select 1" }\n',
            "",
        )
        or ""
    )
    script = str(workspace / "meta-platform/scripts/fix-db.sh")
    assert "Section 3 Item A.6" in (
        find_write_deny_reason(
            payload,
            script,
            "psql -c 'ALTER USER postgres PASSWORD foo'\n",
            "",
        )
        or ""
    )
    assert (
        find_write_deny_reason(
            payload,
            str(workspace / "meta-platform/scripts/probe.sh"),
            "psql -c 'select 1'\n",
            "",
        )
        is None
    )


def test_mutating_sql_file_skips_docs_data_and_non_script_code(
    workspace: Path,
) -> None:
    """Docs, data files, and non-script sources skip the SQL file guard."""
    payload = _payload(workspace)
    prose = (
        "does not grant create\n"
        "Revoke Root Token\n"
        "create role for operator\n"
        "update the set of items\n"
        "UPDATE users SET pass = 'x'\n"
        "DELETE FROM users\n"
        "ALTER USER postgres\n"
    )
    doc_paths = [
        workspace / "parent-group-governance/stdout.md",
        workspace / "meta-platform/scripts/README.md",
        workspace / "meta-platform/scripts/README.md.j2",
        workspace / ".gitlab/merge_request_templates/Default.md",
        workspace / "config/policies.yaml",
        workspace / "internal/rbac/grant.go",
        workspace / "tests/test_sql_guard.py",
        workspace / ".git/COMMIT_EDITMSG",
    ]
    for path in doc_paths:
        assert find_write_deny_reason(payload, str(path), prose, "") is None


def test_mutating_sql_file_allows_comments_and_non_sql_ops(
    workspace: Path,
) -> None:
    """Comments, truncate flags, and English echo lines in scripts pass."""
    payload = _payload(workspace)
    shell_text = (
        "# Revoke Root Token and ALTER USER on rotation\n"
        "# create role for CI runner\n"
        "truncate -s 0 /tmp/app.log\n"
        "truncate --size=0 /tmp/err.log\n"
        "echo 'update the set of caches'\n"
        "echo 'grant permission to read'\n"
        "echo 'create user in Vault'\n"
        "psql -c 'select 1'\n"
    )
    script = workspace / "meta-platform/scripts/cleanup.sh"
    assert find_write_deny_reason(payload, str(script), shell_text, "") is None

    sql_text = (
        "-- ALTER USER postgres PASSWORD 'foo'\n"
        "/*\n"
        "  DROP TABLE users;\n"
        "  TRUNCATE sessions;\n"
        "*/\n"
        "SELECT 1;\n"
    )
    query = workspace / "meta-platform/scripts/query.sql"
    assert find_write_deny_reason(payload, str(query), sql_text, "") is None
