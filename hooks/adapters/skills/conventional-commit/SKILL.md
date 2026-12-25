---
name: conventional-commit
description: >
    Draft Conventional Commit headers of the form type(scope): description.
    Use when the owner asks for a commit message, Conventional Commit, or /commit
    outside the generic-agent-criteria-source SoC batch flow.
when-to-use: commit message, Conventional Commit, git commit
---

# Conventional Commit

The commit header format MUST follow `type(scope): description`. Commit types MUST conform to `@commitlint/config-conventional`. The header MUST state why the change was made in addition to what was changed. The header length SHOULD remain under 100 characters when required by repository convention.

Standard commits MUST omit the commit message body. Before drafting a Pull Request or Merge Request merge commit message, the Agent MUST inspect recent commits on the target branch (`git log <target-branch> -n 5`) to match repository merge-commit conventions. A commit message generated for merging a Pull Request or Merge Request MUST include a bulleted body (`- ...`) recording WHY and net final outcomes whenever the repository uses multi-line squash-merge commits. When the Pull Request or Merge Request is a single small change and the target branch uses prose summaries, the commit message body MUST draw primarily from the `Summary` text of that Pull Request or Merge Request. Commit headers and merge commit bodies MUST conform to § 302 across all English prose (including § 302(e) prohibiting causal or purpose `"so"` conjunctions and § 302(g) requiring literal technical verbs). Code identifiers, file paths, flags, environment variables, CLI commands, and version tags in commit headers and merge commit bodies MUST be wrapped in backticks (`` ` ``) whenever repository history uses backticks.

Executing `git commit` or `git add` MUST NOT occur unless the owner explicitly requested execution in the current turn via an authorized phrase such as 「去執行」 or 「跑這個」. Executing `git push` is strictly prohibited.

SoC batched commits MUST remain in the installed `skill-layer-commit-soc` skill under the active client skill directory (`~/.grok/skills/`, `~/.claude/skills/`, or `~/.gemini/config/skills/`). This skill MUST NOT replace that layer.
