"""Terraform, Ansible, Vault, and generic module write gates."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from engineering_principles.gates import RULE_GENERIC_ENV_AND_PROVIDER
from engineering_principles.gates import RULE_RUNTIME_AND_SQL_SAFETY
from engineering_principles.gates import has_added_match
from engineering_principles.gates import render_cite
from engineering_principles.gates.planning import find_missing_manifest_reason
from engineering_principles.gates.planning import find_missing_planning_reason
from engineering_principles.gates.planning import find_planning_write_reason
from engineering_principles.gates.planning import inspect_planning_status
from engineering_principles.gates.planning import load_manifest_status
from engineering_principles.gates.sql import find_guest_sql_command_reason
from engineering_principles.gates.sql import find_iac_sql_reason
from engineering_principles.gates.sql import find_mutating_sql_file_reason
from engineering_principles.runtime.config import ANSIBLE_IDEMPOTENT_RE
from engineering_principles.runtime.config import ANSIBLE_SHELL_RE
from engineering_principles.runtime.config import BOOTSTRAPPER_NAME_RE
from engineering_principles.runtime.config import ENV_ALIAS_RE
from engineering_principles.runtime.config import GENERIC_MODULE_NAME_RE
from engineering_principles.runtime.config import GENERIC_MODULE_RE
from engineering_principles.runtime.config import HARDCODED_VAULT_PRODUCTION_RE
from engineering_principles.runtime.config import LEAVE_GENERIC_RE
from engineering_principles.runtime.config import LEAVE_GUEST_SQL_RE
from engineering_principles.runtime.config import PRODUCT_TOKEN_RE
from engineering_principles.runtime.config import PROVISIONER_RE
from engineering_principles.runtime.config import RANDOM_PASSWORD_RE
from engineering_principles.runtime.config import READ_ONLY_CMD_RE
from engineering_principles.runtime.config import SECRET_MINT_LAYER_RE
from engineering_principles.runtime.config import TAUTOLOGICAL_PROVIDER_RE
from engineering_principles.runtime.config import VAULT_CREDENTIAL_MODULE_RE
from engineering_principles.runtime.config import WRITE_CMD_RE
from engineering_principles.runtime.paths import is_ansible_path
from engineering_principles.runtime.paths import is_governed_path
from engineering_principles.runtime.paths import is_self_path
from engineering_principles.runtime.paths import normalize_posix
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state


def is_generic_module(path: str) -> bool:
    """Return True for shared Terraform modules or utils_* roles."""
    return bool(GENERIC_MODULE_RE.search(normalize_posix(path)))


def _normalize_resolved_posix(path: str) -> str:
    """Resolve path before normalizing separators to POSIX slashes."""
    candidate = Path(path).expanduser()
    try:
        target = candidate.resolve()
    except OSError:
        target = candidate
    return normalize_posix(str(target))


def is_secret_mint_layer(path: str) -> bool:
    """Return True for vault, credential, pki, identity, or approle layers."""
    posix_path = _normalize_resolved_posix(path)
    if "/terraform/layers/" not in posix_path:
        return False
    return bool(SECRET_MINT_LAYER_RE.search(posix_path))


def is_consumer_layer(path: str) -> bool:
    """Return True for a Terraform layer that must not mint secrets."""
    posix_path = _normalize_resolved_posix(path)
    if "/terraform/layers/" not in posix_path:
        return False
    return not is_secret_mint_layer(posix_path)


def is_introduced_bootstrapper_name(path: str) -> bool:
    """Return True when a new path still uses the bootstrapper token."""
    candidate = Path(path).expanduser()
    if not BOOTSTRAPPER_NAME_RE.search(normalize_posix(str(candidate))):
        return False
    current = candidate
    while not current.exists() and current != current.parent:
        if BOOTSTRAPPER_NAME_RE.search(current.name):
            parent = current.parent
            for ancestor in [parent, *parent.parents]:
                if ancestor.exists() and BOOTSTRAPPER_NAME_RE.search(
                    ancestor.name
                ):
                    return False
            return True
        current = current.parent
    return False


def record_leave(payload: dict[str, Any], prompt: str) -> dict[str, Any]:
    """Record owner leave phrases from the current prompt."""
    state = load_state(payload)
    changed = False
    if prompt and prompt != state.get("last_prompt"):
        state["last_prompt"] = prompt
        changed = True
    if LEAVE_GENERIC_RE.search(prompt):
        state["generic_leave"] = True
        named = [
            item.group(0) for item in GENERIC_MODULE_NAME_RE.finditer(prompt)
        ]
        if named:
            existing = [
                str(item) for item in state.get("generic_leave_modules", [])
            ]
            for item in named:
                if item not in existing:
                    existing.append(item)
            state["generic_leave_modules"] = existing
        changed = True
    if LEAVE_GUEST_SQL_RE.search(prompt):
        state["guest_sql_leave"] = True
        changed = True
    if changed:
        persist_state(payload, state)
    return state


def has_generic_leave_cover(state: dict[str, Any], path: str) -> bool:
    """Return True when session leave covers this generic module path."""
    if not state.get("generic_leave"):
        return False
    modules = [str(item) for item in state.get("generic_leave_modules", [])]
    if not modules:
        return True
    posix_path = _normalize_resolved_posix(path)
    return any(fragment in posix_path for fragment in modules)


def has_env_alias_in_generic(text: str) -> bool:
    """Return True when an environment alias is hardcoded in the text."""
    for line in text.splitlines():
        if not ENV_ALIAS_RE.search(line):
            continue
        if re.search(r"(forbid|MUST NOT|do not)", line, re.I):
            continue
        if line.lstrip().startswith("#"):
            continue
        return True
    return False


def find_command_without_path_reason(
    payload: dict[str, Any],
    state: dict[str, Any],
    command: str,
) -> str | None:
    """Return a deny reason for a shell mutation that names no file path."""
    if (
        WRITE_CMD_RE.search(command)
        and GENERIC_MODULE_RE.search(normalize_posix(command))
        and not has_generic_leave_cover(state, command)
    ):
        return render_cite(
            "Section 3 Item A.2",
            command,
            GENERIC_MODULE_RE,
            "A shell write targeting terraform/modules or "
            "ansible/roles/utils_* needs owner leave this session. "
            "Owner phrase: allow generic module.",
        )
    if READ_ONLY_CMD_RE.search(command):
        return None
    if not WRITE_CMD_RE.search(command):
        return None
    manifest_status = load_manifest_status(payload)
    if manifest_status is not None:
        return find_missing_manifest_reason(
            command, manifest_status, state, is_command=True
        )
    if is_governed_path(command):
        return find_missing_planning_reason(
            command, inspect_planning_status(payload, state)
        )
    return None


def find_ansible_shell_reason(path: str, text: str, before: str) -> str | None:
    """Return a deny reason for a new non-idempotent Ansible shell task."""
    if not is_ansible_path(path):
        return None
    if Path(path).suffix.lower() not in {".yaml", ".yml", ".j2"}:
        return None
    if not has_added_match(before, text, ANSIBLE_SHELL_RE):
        return None
    if ANSIBLE_IDEMPOTENT_RE.search(text):
        return None
    return render_cite(
        RULE_RUNTIME_AND_SQL_SAFETY,
        text,
        ANSIBLE_SHELL_RE,
        "ansible.builtin.shell and command require changed_when, "
        "creates, or removes.",
    )


def find_generic_module_write_reason(
    state: dict[str, Any], path: str, text: str, before: str
) -> str | None:
    """Return deny reason for generic module violations."""
    if not is_generic_module(path):
        return None
    if not has_generic_leave_cover(state, path):
        return render_cite(
            "Section 3 Item A.2",
            "",
            None,
            f"Generic module {path} is shared. Do not edit it without owner "
            "leave for this module in this session. Owner phrase: "
            "allow generic module.",
        )
    if has_added_match(before, text, HARDCODED_VAULT_PRODUCTION_RE):
        return render_cite(
            RULE_GENERIC_ENV_AND_PROVIDER,
            text,
            HARDCODED_VAULT_PRODUCTION_RE,
            "Generic module still cannot hardcode vault.production. "
            "The caller binds the Vault provider.",
        )
    if has_added_match(before, text, TAUTOLOGICAL_PROVIDER_RE):
        return render_cite(
            RULE_GENERIC_ENV_AND_PROVIDER,
            text,
            TAUTOLOGICAL_PROVIDER_RE,
            "Tautological providers map vault = vault is forbidden.",
        )
    if has_added_match(before, text, PRODUCT_TOKEN_RE):
        return render_cite(
            "Section 3 Item A.5",
            text,
            PRODUCT_TOKEN_RE,
            "Generic module still cannot name a product in variables, "
            "resources, tags, or outputs. The caller supplies those "
            "values.",
        )
    if has_env_alias_in_generic(text) and (
        not before or not has_env_alias_in_generic(before)
    ):
        return render_cite(
            RULE_GENERIC_ENV_AND_PROVIDER,
            text,
            ENV_ALIAS_RE,
            "Generic module still cannot hardcode environment aliases "
            "such as prod, stg, or dev.",
        )
    return None


def find_iac_policy_write_reason(
    path: str, text: str, before: str
) -> str | None:
    """Return deny reason for IaC naming and resource policy violations."""
    if path and is_introduced_bootstrapper_name(path):
        return (
            "99-hook-contract.md Section 3 Item A.5. Name gate: do not create "
            "a new path that still says bootstrapper. Existing leftover paths "
            "may remain until the planned rename. "
            "Do not rewrite the content to evade this rule."
        )

    if is_consumer_layer(path) and (
        has_added_match(before, text, RANDOM_PASSWORD_RE)
        or has_added_match(before, text, VAULT_CREDENTIAL_MODULE_RE)
    ):
        return render_cite(
            f"{RULE_RUNTIME_AND_SQL_SAFETY} / ENGINEERING_PRINCIPLES Section 3",
            text,
            RANDOM_PASSWORD_RE
            if RANDOM_PASSWORD_RE.search(text)
            else VAULT_CREDENTIAL_MODULE_RE,
            "Secret ownership: random_password and vault-credential writes "
            "belong in a vault, credential, pki, identity, or approle layer. "
            "This consumer layer reads a Vault path.",
        )

    if has_added_match(before, text, TAUTOLOGICAL_PROVIDER_RE):
        return render_cite(
            RULE_GENERIC_ENV_AND_PROVIDER,
            text,
            TAUTOLOGICAL_PROVIDER_RE,
            "Tautological providers map vault = vault is forbidden.",
        )

    if has_added_match(before, text, PROVISIONER_RE):
        return render_cite(
            RULE_RUNTIME_AND_SQL_SAFETY,
            text,
            PROVISIONER_RE,
            "local-exec and remote-exec are forbidden in automation.",
        )
    return None


def find_sql_and_task_write_reason(
    path: str, text: str, before: str
) -> str | None:
    """Return deny reason for embedded SQL or unverified shell tasks."""
    return (
        find_ansible_shell_reason(path, text, before)
        or find_iac_sql_reason(path, text, before)
        or find_mutating_sql_file_reason(path, text, before)
    )


def find_write_deny_reason(
    payload: dict[str, Any],
    path: str,
    text: str,
    command: str,
    before: str = "",
) -> str | None:
    """Return a deny reason for a forbidden write, or None to allow."""
    state = load_state(payload)
    if path and is_self_path(path):
        return None

    reason = find_guest_sql_command_reason(state, command)
    if reason:
        return reason

    if command and not path:
        return find_command_without_path_reason(payload, state, command)

    if not path:
        return None

    return (
        find_generic_module_write_reason(state, path, text, before)
        or find_iac_policy_write_reason(path, text, before)
        or find_sql_and_task_write_reason(path, text, before)
        or find_planning_write_reason(payload, state, path)
    )
