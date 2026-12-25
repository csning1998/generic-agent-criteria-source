---
name: mr-template
description: >
    Fill a merge request or pull request body from the repository template.
    Use when the owner asks to write an MR, PR, Changes, or Fixes section.
when-to-use: merge request, pull request, MR body, PR body, Changes, Fixes
---

# MR or PR template

The repository MR or PR template MUST be opened before drafting. GitLab uses `.gitlab/merge_request_templates/default.md`. GitHub uses `.github/pull_request_template.md`. The headings from the specified template file MUST be followed.

When the owner explicitly requests a single section of the template, such as `Summary`, `Changes`, or `Fixes`, the Agent MUST output only that requested section in the template format and MUST omit all other sections.

The Changes section MUST describe only the net difference from the last merged MR to the current submission. The Fixes section MUST record only inherited defects. Listing temporary mistakes introduced and subsequently fixed within this branch is strictly prohibited. Every `Changes` entry MUST state only architectural rationale and net state transitions, and MUST NOT narrate file-by-file `git diff` changes. Each change MUST belong to exactly one `h3` subsection without cross-subsection duplication or artificial item-count symmetry.

For a single-concern MR, `## Summary` MUST remain a single concise sentence, and unused or redundant `h3` subsections (`Core Architecture`, `Fixes & Technical Debt`, `Refactoring`) MUST be omitted rather than repeating the same change under a second heading. Inapplicable verification checklist items (such as `Not applicable` entries) MUST be omitted. Internal planning identifiers (such as `ADR-*`, `Step *`, `Stage *`, and planning-document references) MUST NOT appear in the MR or PR body. Entries under `## Changes` MUST NOT enumerate file paths, removed constants, struct fields, extracted helper names, or line-level code moves visible in `git diff`. State only the problem cause and net behavioral outcome.

Creating the MR or PR on GitLab or GitHub MUST NOT occur unless the owner explicitly requested execution in the current turn.
