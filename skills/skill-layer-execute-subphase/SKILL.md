---
name: skill-layer-execute-subphase
effort: medium
description: >
    Execute one atomic roadmap sub-phase or slice in an isolated branch and
    conversation using backward-chained completion boundaries and multi-stage
    Red-Green TDD checkpoints: derive the outer-loop Definition of Done from
    the parent goal first, run ordered inner-loop Red-Green checkpoints with
    zero regression, reconcile results back to the parent goal, triage
    live-environment verification necessity, and optionally draft a lean MR
    body, merge commit message, and SubphaseWalkthrough artifact only when the
    owner explicitly asks after all branch work is finished. Use when the owner
    starts a slice or sub-phase
    refactor/feature in a side thread or fresh conversation.
metadata:
    short-description: "Backward-chained sub-phase TDD execution and handoff"
---

# Execute sub-phase

Layer for isolated slice delivery (Paradigm B orchestration composing `tdd-cycle`, `mr-template`, `conventional-commit`, and handing off to `skill-layer-update-architecture-docs`).

## When to Use

The owner opens a side thread or fresh conversation to execute one atomic slice or sub-phase from an implementation plan (such as a contract refactor, module hardening slice, or mechanical rename slice).

## Input Requirements

- Required: target repository root, parent goal or milestone reference, and slice scope (from an implementation plan or owner prompt).
- Required when touching shared modules (`terraform/modules/`, `ansible/roles/utils_*`): literal `allow generic module` in the owner prompt before mutating files.
- Optional: target branch name or prefix (`refactor/`, `fix/`, `feat/`). Branch names, test filenames, and commit headers MUST be domain-semantic and MUST NOT embed transient planning or phase numbers (`phase-*`, `5c-*`, `step-*`).

## Process

1. **Backward-Chained Alignment and Completion Boundary**:
   - Read the parent goal item, target repo `git status`, active branch, `main` baseline, existing repo and sibling-repo conventions, linters, tests, schemas, and all affected call sites.
   - Work backwards from the parent goal to state three items before creating a branch or editing any file:
     - **End-State Contract (Outer-Loop DoD)**: exact verifiable invariants proving this slice is complete and advances the parent goal.
     - **Non-Goals (Deferred Boundary)**: adjacent work explicitly left to later slices or live-environment stages.
     - **Checkpoint Matrix (`1..N`)**: ordered cohesive inner-loop code/test checkpoints arranged by dependency DAG and risk, listing target branch prefix, test file(s), minimal production file(s), Red assertion, Green exit condition, regression check, and authorization gate per row. Do NOT add MR drafting, commit message drafting, or `SubphaseWalkthrough` emission as a checkpoint row.
   - Wait for owner confirmation before creating a branch or editing files.

2. **Multi-Stage Red-Green Loop (Checkpoints `1..N`, composing `tdd-cycle`)**:
   - Execute checkpoints sequentially from `1` to `N` (or present one cohesive batched Red matrix within a single test file under § 202(c) while transitioning Green one cohesive logic unit at a time).
   - **Red `i`**: mutate only the test file(s) (and minimal compilation stubs when required) expressing checkpoint `i`'s missing contract. Run the test suite as a standalone shell command (never chained with `; linter`) to verify a logical assertion failure rather than tooling error. Run applicable linters in a separate command and resolve all lint issues before presenting. Report the failing assertion, tie it back to its Checkpoint Matrix row, and stop for explicit owner chat authorization.
   - **Green `i`**: mutate only the minimal production files required to pass checkpoint `i`. Re-run the test suite as a standalone command to confirm checkpoint `i` passes and checkpoints `1..i-1` show zero regression. Re-run all applicable linters, schema/doc introspection, and syntax checks. Report concise verification results (§ 111), print the single-line Conventional Commit `git add` and `git commit -m "..."` command without executing it, and stop for owner direction without drafting MR bodies, merge commit messages, or walkthroughs unless explicitly requested.
   - Never carry Green authorization across checkpoints or into newly discovered defects; any new behavioral defect starts a fresh Red checkpoint.
   - A bare Green authorization (such as `轉綠`) applies strictly to the active pending Red-to-Green checkpoint. If no Red checkpoint is pending, stop and ask the owner to clarify the intended next step instead of triggering delivery or MR drafting.

3. **End-State Reconciliation**:
   - After checkpoint `N` turns Green, verify every item in the End-State Contract against the parent goal one by one.
   - Confirm diff scope excludes every Non-Goal / deferred item.
   - If a gap remains against the End-State Contract, propose a new checkpoint `N+1` instead of declaring completion.

4. **Live-Environment Verification Triage**:
   - Evaluate residual unverified risk left after unit, contract, and syntax checks.
   - When asked whether live VM or cluster verification is needed, state marginal coverage gain and the minimum deployment-chain frontier (exact step and VM count) required to observe that risk. Provide one recommendation.

5. **Delivery Artifacts (`mr-template` and `conventional-commit`, strictly on explicit ask)**:
   - Do NOT draft an MR body, merge commit message, or `SubphaseWalkthrough` while branch work is still in progress or without an explicit owner request in the current turn.
   - Only when all planned work in the branch is finished AND the owner explicitly asks for MR or handoff artifacts: draft a lean MR body from `.gitlab/merge_request_templates/Default.md` (single-sentence summary for single-concern MRs, omit redundant `h3` headings), inspect `git log <target-branch> -n 5`, and emit the Merge Commit Message and `SubphaseWalkthrough` artifact.

6. **Main-Thread Handoff**:
   - Never mutate `planning/` inside an implementation slice unless explicitly asked. Hand off `SubphaseWalkthrough` to the main thread to trigger `skill-layer-update-architecture-docs` after merge.

## Output

Artifact `SubphaseWalkthrough` (rendered as concise Markdown sections for main-thread handoff):

```json
{
    "repo": "/absolute/path",
    "parent_goal": "step-c5-2-8",
    "slice": "slice-id",
    "branch": "refactor/example-slice",
    "base_commit": "0000000",
    "head_commit": "1111111",
    "end_state_contract": ["invariant-1", "invariant-2"],
    "deferred_items": ["cross-repo-callers", "live-vm-check"],
    "checkpoints": [
        {
            "id": "1",
            "concern": "contract-case",
            "red_commit": "54f5508",
            "green_commit": "3da9791"
        }
    ],
    "goal_alignment": "all end-state contract items met",
    "verification_summary": "standalone test suite + lint + syntax checks passed",
    "next_slice": "next-slice-id",
    "planning_handoff": "skill-layer-update-architecture-docs"
}
```

## Validation Checklist

- [ ] End-State Contract, Non-Goals, and Checkpoint Matrix confirmed before branch creation or file mutation
- [ ] Each Red checkpoint modified test files (plus minimal stubs if needed) only and ran test command standalone
- [ ] Each Green checkpoint executed only after explicit owner chat authorization scoped to that checkpoint
- [ ] Prior checkpoints passed with zero regression at each Green step
- [ ] End-State Reconciliation confirmed every DoD item against the parent goal without scope leak
- [ ] All applicable linters, syntax checks, and standalone tests passed
- [ ] No `git add`, `git commit`, or `git push` executed without explicit turn authorization
- [ ] MR body, merge commit message, and `SubphaseWalkthrough` emitted only on explicit owner ask after branch work completed, without mutating `planning/` out of scope
- [ ] Branch name, test filenames, and commit headers contain zero transient planning or phase numbers

## Backtrack Triggers

- Branch already exists with unexpected commits: inspect `git log` and stop for owner instruction.
- Same checkpoint fails verification twice or breaks caller contracts: halt and escalate model per ADR-175.
- Ambiguous short reply (such as `轉綠`) arrives when no Red checkpoint is pending: halt and ask the owner for the intended next action rather than advancing into MR or delivery steps.
- End-State Reconciliation exposes an uncovered parent-goal invariant: add a new Red checkpoint before delivery.
- Scope expands into another slice or consumer repo: record out-of-scope items under `deferred_items` and keep diffs confined to the active slice.

## Example

Owner opens a side thread for a contract slice (`utils_vault_api`), confirms the End-State Contract, Non-Goals, and Checkpoint Matrix (`refactor/utils-vault-api-contract`), approves each Green step after standalone Red failures, verifies every contract invariant back against Step C.5, triages live-VM necessity, and receives the lean MR body, merge commit message, and `SubphaseWalkthrough` on explicit ask once branch work finishes.
