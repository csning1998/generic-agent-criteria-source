# **§ 304. Comment Standards and Lifecycle**

Lexical, symbol, referent, and English syntactic constraints in code comments derive from § 302 and § 305(b) through § 305(c).

- **(a) Comment Lifecycle and Scope**：
    - Default state is zero comments. A code comment MAY appear only when source code cannot express a non obvious architectural constraint, operational boundary, or design trade off (WHY).
    - Restating behavior which source code or `git diff` already shows (WHAT), cataloging discarded designs, and writing out of scope session notes into source files are prohibited.
    - Each code comment MUST express exactly one claim and MUST NOT exceed three lines. Whole system or multi step explanations MUST reside in a narrative file or runbook.
    - Temporary Traditional Chinese comments during development MUST be converted into compliant English prior to opening an MR or PR.
    - When editing an existing file, comments inside that file containing fragmented multi-sentence phrasing, semicolon-joined clauses, or § 302 prohibited wording (`so`, `would otherwise`, `rather than`, `carry`/`carries`, `hold`/`holds`, `stay`/`stays`) MUST be rewritten into a single compliant claim or removed when restating source code.
- **(b) Comment Syntax and Framing**：
    - Standard comment markers MUST be used without decorative divider lines (such as `# ====` or `# ----`), anthropomorphic diction, or community slang. Terminology MUST match official documentation of the target technology stack.
    - A contrast clause (`instead of B` or `rather than B`) MAY remain only when substituting `B` would break a contract or introduce a defect. Defensive justification of one valid option among equals and analogies to separate cases (such as `"just as with X"`) are prohibited.
    - Mechanisms and invariants MUST be stated as system properties using one nominalized action paired with one participial consequence rather than chronological step narration.
    - Active voice applies only when the grammatical subject is the function or mechanism performing the action. Hypothetical consequences of rule violations MUST use passive or stative constructions.
