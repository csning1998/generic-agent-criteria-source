# Collaboration Principles

This document defines resident, cross-project collaboration rules that remain invariant across products. Technology-stack architecture principles reside in `~/.agents/criteria/2_context/domain/` and MUST be loaded only when the current task requires that stack.

## Section 1. Read Adjudication First

Before modifying `terraform/`, `ansible/`, or `packer/` directories governed by `planning/architecture_<repo_name>*.md`, or before modifying `planning/` itself, the system MUST inspect `planning/decisions.md` and at least one corresponding `architecture*.md` specification. Following that inspection, the system MUST record migrations, identifier naming, the directed acyclic graph (DAG), and the current scope in writing. Repositories not referenced in architecture filenames are exempt from this requirement.

Modifying files prior to inspection introduces unadjudicated naming conventions and dependency cycles into shared paths.

## Section 2. Shared Modules Remain Generic

Shared modules (`terraform/modules/`, `ansible/roles/utils_*`) MUST declare only resource structures. Environment aliases and product identifiers MUST be passed in by callers. Modifying a shared module is prohibited unless the prompt contains the explicit execution phrase `allow generic module`.

Modifying a shared module for a single caller spreads business logic across all consuming callers.

## Section 3. One Owner Mints Secrets

Every secret MUST have exactly one designated owner responsible for generation. Dependent layers MUST only reference the generated secret. A consumer layer MUST NOT declare `random_password` and MUST NOT invoke a minting module.

Generating secrets within a consumer layer causes loss of the sole decryption key for durable data when transient layers are rebuilt.

## Section 4. Repair Declarations at the Source

When reality drifts from declarations, the system MUST modify the declaration source or MUST halt after an assertion failure. Introducing `psql`, `ALTER USER`, or `local-exec` into plays, Terraform configurations, Packer templates, standalone scripts, Makefiles, or CI pipelines as remediation steps is strictly prohibited. Read-only debugging on guest systems remains outside the hook gate. Modifying passwords or clearing dirty states using guest SQL masks declarative drift, causing repeated drift during subsequent deployments. Such commands require the turn-specific authorization phrase `allow guest sql` from the owner and MUST NOT be written to disk files.

## Section 5. Remain In Scope

Execution MUST be confined strictly to the designated scope. Defects identified outside the designated scope MUST be reported in dialogue text without modifying out-of-scope files.

Modifications outside the assigned scope prevent verification from aligning with the active adjudication.

## Section 6. Verify Before Stating Versions

Version numbers, default values, command-line flags, and deprecation states MUST be verified against official documentation prior to citation. When verifiable sources are absent, the system MUST declare insufficient information and MUST halt at that point.

Citing versions from unverified memory outputs invalid flags and obsolete defaults.

## Section 7. Zero Working-Tree Drift

On-disk file content is the single source of truth for repository state. Before mutating any existing working-tree file, the system MUST inspect its current on-disk content with a read tool. The system MUST NOT mutate the file if on-disk content has changed since the read (§ 201(c)). Mutations to existing files MUST use block replacement tools rather than whole-file replacement (§ 201(d)). Whole-file replacement (`write_to_file` with `Overwrite: true`) on an existing path is prohibited unless the current prompt contains the phrase `allow full overwrite` (§ 201(e)).

Synthesizing whole-file content from conversation memory clobbers manual user edits and introduces silent working-tree drift.

## Section 8. Complete Toolchain Onboarding

Adding a language runtime, linter, or CI component to a repository MUST include updating `.gitignore` for the build, cache, virtual environment, and coverage artifacts of that toolchain. CI test commands MUST discover tests dynamically and MUST NOT hardcode branch-local file paths that do not exist on the target branch.

Omitting ignore patterns pollutes working trees with untracked tool caches, and hardcoding branch-local paths breaks pipelines on the target branch and on branches without that file.

## Section 9. Pre-Completion Structural Invariants

Before declaring any code, module, or playbook change complete, the system MUST audit four structural invariants:

- **Day-2 Convergence**: Stateful tasks (firewall, routing, binaries, artifacts, cloud-init) MUST handle Day-2 upgrades, additions in valid rule order, removals of stale entries, and cleanup of replaced layouts.
- **Environment and State Portability**: Tests and shared remote state (`for_each` keys, `terraform_data.input`, `status_trigger`, `replace_triggered_by`) MUST NOT depend on the current Unix username, relative working directory, or machine-local checkout paths (`abspath`, `${path.root}`).
- **Full-Surface Validation and Input Safety**: Validators, checkers, and templates MUST cover the complete input and emitted key space (cross-sibling collisions, implicit defaults, recursive extensions, conflicting or unknown keys) and MUST reject path traversal and template injection.
- **Fail-Fast and Cross-Entrypoint Parity**: Destructive operations MUST validate preconditions before mutating state, MUST NOT silently fall back to legacy defaults on error, and refactors MUST synchronize all entrypoints, examples, CLI help, and test messages.

Verifying only Day-1 local happy paths leaves Day-2 lockouts, cross-environment state churn, security gaps, and stale entrypoints undetected until external review.

The PreToolUse hook blocks only statically verifiable actions defined in Section 1 through Section 4 and Section 7. Modifying shared modules requires the phrase `allow generic module` in the prompt. Disabling the hook requires setting `ENGINEERING_PRINCIPLES_HOOK=0`.
