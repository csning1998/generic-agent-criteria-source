---
name: tdd-cycle
description: >
    Run a Test Driven Development cycle aligned to § 202.
    Use when the owner or project declares TDD, when writing tests or
    production code under that declaration, or when the tdd scenario
    gate loads this skill.
when-to-use: TDD, red green, failing test first, tdd-cycle
---

# TDD cycle

Process aligns to `2_context/202_Test_Driven_Development.md`.

1. Establish the minimal function shells, type signatures, and stub exports necessary for test compilation and module resolution.
2. Write the automated test which expresses the missing behavior.
3. Each Red-Green cycle MUST map to one cohesive checkpoint derived from the active slice's completion boundary (one package or concern at a time); combining unrelated packages in one Red step is prohibited.
4. A build script or wrapper MUST NOT be created or updated to reference a package path whose compilable stub does not yet exist on disk.
5. Run the automated test as a standalone shell command (do NOT chain it with `; linter` in the same invocation) to preserve its exit status and confirm the test fails with a logical assertion error rather than a compilation or missing module error.
6. Run every project linter and static typecheck which applies to the modified test and stub files. Resolve every failure in the same step before presenting the failing test result.
7. Present the failing assertion test output to the owner in response prose and stop tool calls. When verifying Ansible or Terraform targets, include the exact copy-pasteable verification CLI commands (test execution, syntax check, and linters) that reproduce the reported result. Do not invoke `ask_question` or any interactive dialog to request or substitute for green authorization. Wait until the owner explicitly authorizes the green step in a direct chat message in the same or a later turn.
8. After the chat authorization, write the minimal production change to satisfy the assertions. Reexecute the minimal automated test set. Reexecute every applicable project linter and formatter check (`ruff format --check` or equivalent). Report results under § 111, including the exact copy-pasteable verification CLI commands whenever verifying Ansible or Terraform targets. When performing a structural refactor or before presenting an MR body, reexecute the full relevant test suite after the final edit. Green authorization ends with that cycle; any subsequent behavioral defect discovered during live or e2e verification MUST start a new Red step before modifying production code.

Hygiene work MUST be completed by the system. Asking the owner whether to fix a lint failure MUST NOT replace that fix. Mutations outside the authorized duty MUST NOT proceed. Comment-only edits, formatting-only edits, and supplemental boundary tests covering existing passing functionality do not require manufacturing a failing test.

For IaC targets under § 202, write native automated tests rather than ad-hoc Python string-parsing scripts: use `*.tftest.hcl` with `terraform test` (or `tofu test`) for Terraform/OpenTofu, and native Ansible test playbooks under `tests/` with `ansible-playbook` (including negative fixtures proving assertions reject forbidden inputs and missing required keys) for Ansible roles and playbooks.
