"""Register regex patterns and pure text-scanning rules for PostToolUse."""

from __future__ import annotations

import re
from collections.abc import Iterator


# Register checks run after the write lands on disk. PreToolUse may still
# deny a subset of cases. This pass reviews the composed file either way.
BARE_IT_PATTERN = re.compile(r"(?:#|//).*\bit\b", re.IGNORECASE)
# BARE_THEM_PATTERN always treats the token as a pronoun. A determiner
# reading, permitted right before a noun, remains a separate case handled
# by the demonstrative patterns below.
BARE_THEM_PATTERN = re.compile(r"(?:#|//).*\bthem\b", re.IGNORECASE)
# The exception-implying adverb this pattern targets is banned outright
# by 401(f). A determiner reading offers no exception here.
OTHERWISE_PATTERN = re.compile(r"(?:#|//).*\botherwise\b", re.IGNORECASE)
COMMA_SO_PATTERN = re.compile(r"^\s*(?:#|//).*,\s*so\b", re.IGNORECASE)
# Spaced causal connector. Non-modal shapes such as a restored path after
# the connector match. Hyphenated forms such as "so-called" remain outside
# this pattern.
BARE_SO_PATTERN = re.compile(
    r"(?:#|//).*(?<=\s)so(?=\s)",
    re.IGNORECASE,
)
# Flags a contrast clause for the 401(d) Defensive Fluff Versus Guardrail
# Test. The judgment call about substitution risk remains with the agent
# reviewing that specific clause.
CONTRAST_CLAUSE_PATTERN = re.compile(
    r"(?:#|//).*(?:\brather than\b|,\s*not\b)", re.IGNORECASE
)
TEMPORAL_DEPENDENCY_PATTERN = re.compile(
    r"^\s*(?:#|//).*\b(this session|current session|mid-session|"
    r"has been observed|this task|current task|current fix|this fix|"
    r"currently|for now|as of now|at the moment|for the time being|"
    r"temporarily|recently|right now|nowadays)\b",
    re.IGNORECASE,
)
COMMENT_LINE_PATTERN = re.compile(r"^\s*(?:#|//)")
MAX_COMMENT_BLOCK_LINES = 3
# A markdown prose line lacks a comment marker. Each line gets a
# virtual "# " prefix before the same comment-scoped patterns run.
MARKDOWN_GLOBS = ("*.md", "*.mdx")
# A fenced code block is excluded from the prose scan below.
CODE_FENCE_PATTERN = re.compile(r"^\s*```")

# VIOLATION tags a deterministic, unconditional 401 ban on one word or
# symbol. REMINDER tags a heuristic proxy for a rule 401 itself asks the
# agent to classify, or a proxy which cannot fully rule out a false match.
VIOLATION = "VIOLATION"
REMINDER = "REMINDER"

# A genitive 's reads as colloquial in this register regardless of the
# attached noun, per 401(f) Prohibition of Colloquialisms.
POSSESSIVE_APOSTROPHE_PATTERN = re.compile(r"(?:#|//).*\w's\b")
WHICH_WORD_PATTERN = re.compile(r"\bwhich\b", re.IGNORECASE)
THAT_WORD_PATTERN = re.compile(r"\bthat\b", re.IGNORECASE)

# 401(f) Relative Clause Formation: "that" MUST NOT introduce a relative
# clause. This pattern catches only the subject-relative shape. The
# object-relative shape is left to the self-review pass.
THAT_RELATIVE_CLAUSE_PATTERN = re.compile(
    r"\bthat\s+(?:is|are|was|were|has|have|had|carries|consumes|"
    r"holds|reads|resolves|requires|defines|matches|applies|"
    r"governs|must|shall|should|may|can|could|will|would)\b",
    re.IGNORECASE,
)
# 401(f) Impersonal Tone: a bare demonstrative subject (this/that/these/
# those) MUST NOT occupy the subject position. A demonstrative directly
# before a verb or modal trips the check.
DEMONSTRATIVE_SUBJECT_PATTERN = re.compile(
    r"\b(?:this|that|these|those)\s+(?:is|are|was|were|has|have|had|"
    r"must|shall|should|may|can|could|will|would)\b",
    re.IGNORECASE,
)
# 401(f) Impersonal Tone: a bare demonstrative object (this/that/these/
# those) MUST NOT occupy the object position. A demonstrative right
# before clause-ending punctuation reads as a bare pronoun.
DEMONSTRATIVE_OBJECT_PATTERN = re.compile(
    r"\b(?:this|that|these|those)\s*[.,](?:\s|$)", re.IGNORECASE
)
# 401(f) Relative Clause Formation, non-relative use: a sentence-initial
# "Which" is never introducing a relative clause, because a relative
# clause requires an antecedent earlier in the same sentence.
WHICH_SENTENCE_INITIAL_PATTERN = re.compile(r"(?:^|[.!?]\s+)Which\b")
# 401(f) Prohibition of Preposition Stranding: a preposition MUST NOT
# end a clause.
PREPOSITION_STRANDING_PATTERN = re.compile(
    r"\b(?:in|on|at|to|for|with|from|of|by|about|into|onto|through|"
    r"over|under|between|among|against|across|after|before|during)"
    r"\s*[.,](?:\s|$)",
    re.IGNORECASE,
)
# 401(g) Prohibited Symbols: em-dash, en-dash, and arrow glyphs are
# banned outright. A plain hyphen is excluded, because a hyphen also
# forms ordinary compound words (e.g. "non-obvious").
DASH_ARROW_PATTERN = re.compile(r"[–—→←⇒]")
# 401(f) Prohibition of Punctuation-Forced Clauses: a semicolon
# joining two clauses is banned.
SEMICOLON_PATTERN = re.compile(r"(?:#|//).*;")
# 401(f) Impersonal Tone: first-person pronouns MUST NOT be used. The
# capitalized first-person singular pronoun remains the only match this
# pattern needs because a loop variable never uses the capitalization.
FIRST_PERSON_I_PATTERN = re.compile(r"\bI\b")
FIRST_PERSON_WE_PATTERN = re.compile(r"\b(?:we|us|our|ours)\b", re.IGNORECASE)
# 401(f) Prohibition of Bare Negation: a finite verb MUST NOT negate an
# object with a bare "no". "leaving no X" (a participle) and "with no
# X" (a preposition) are excluded by this finite-verb list.
BARE_NEGATION_PATTERN = re.compile(
    r"\b(?:declares?|holds?|carries?|has|have|had|contains?|"
    r"provides?|returns?|accepts?|requires?|reports?|yields?|"
    r"produces?)\s+no\s+\w+",
    re.IGNORECASE,
)
# 401(d) Prohibition of the Defensive Analogy: justifying the current
# case by comparison to an already-tested case is banned outright.
DEFENSIVE_ANALOGY_PATTERN = re.compile(
    r"\b(?:exactly like|just as with|just like)\b", re.IGNORECASE
)


def _find_line_violations(line: str, stripped: str) -> list[str]:
    """Return every per-line register finding line triggers, each tagged."""
    violations: list[str] = []
    checks = (
        (
            BARE_IT_PATTERN,
            f"[{VIOLATION}] bare pronoun 'it' with no antecedent noun: ",
        ),
        (
            BARE_THEM_PATTERN,
            f"[{VIOLATION}] bare pronoun 'them' with no antecedent noun: ",
        ),
        (
            OTHERWISE_PATTERN,
            f"[{VIOLATION}] escape-hatch 'otherwise' implying an "
            "unstated counterfactual: ",
        ),
        (COMMA_SO_PATTERN, f"[{VIOLATION}] comma-'so' causal connector: "),
        (BARE_SO_PATTERN, f"[{VIOLATION}] bare escape-hatch 'so' connector: "),
        (
            CONTRAST_CLAUSE_PATTERN,
            f"[{REMINDER}] contrast clause ('rather than' / ', not ...') "
            "present; classify it against 401(d)'s Defensive Fluff Versus "
            "Guardrail Test before keeping it: ",
        ),
        (
            TEMPORAL_DEPENDENCY_PATTERN,
            f"[{REMINDER}] temporal-dependency language in a comment: ",
        ),
        (
            POSSESSIVE_APOSTROPHE_PATTERN,
            f"[{VIOLATION}] colloquial genitive 's in a comment: ",
        ),
    )
    for pattern, prefix in checks:
        if pattern.search(line):
            violations.append(f"{prefix}{stripped!r}")
    return violations


def _find_comment_body_violations(
    comment_body: str, stripped: str
) -> list[str]:
    """Return every register finding scoped to one comment line, tagged."""
    violations: list[str] = []
    checks = (
        (
            THAT_RELATIVE_CLAUSE_PATTERN,
            f"[{REMINDER}] 'that' looks like it introduces a relative "
            "clause; use 'which' if so: ",
        ),
        (
            DEMONSTRATIVE_SUBJECT_PATTERN,
            f"[{REMINDER}] possible bare demonstrative in subject position: ",
        ),
        (
            DEMONSTRATIVE_OBJECT_PATTERN,
            f"[{REMINDER}] possible bare demonstrative in object position: ",
        ),
        (
            PREPOSITION_STRANDING_PATTERN,
            f"[{REMINDER}] possible stranded preposition at clause end: ",
        ),
        (
            DASH_ARROW_PATTERN,
            f"[{VIOLATION}] em-dash, en-dash, or arrow glyph: ",
        ),
        (
            BARE_NEGATION_PATTERN,
            f"[{REMINDER}] possible bare 'no' negating a finite clause: ",
        ),
        (
            DEFENSIVE_ANALOGY_PATTERN,
            f"[{REMINDER}] possible defensive analogy to a separate case: ",
        ),
    )
    for pattern, prefix in checks:
        if pattern.search(comment_body):
            violations.append(f"{prefix}{stripped!r}")
    if FIRST_PERSON_I_PATTERN.search(
        comment_body
    ) or FIRST_PERSON_WE_PATTERN.search(comment_body):
        violations.append(f"[{VIOLATION}] first-person pronoun: {stripped!r}")
    return violations


def _resolve_markdown_skip(
    raw_line: str,
    stripped: str,
    idx: int,
    in_frontmatter: bool,
    in_fence: bool,
) -> tuple[bool, bool, bool]:
    """Update markdown frontmatter/fence flags and return whether to skip."""
    if in_frontmatter:
        next_frontmatter = not (idx > 0 and stripped == "---")
        return next_frontmatter, in_fence, True
    if CODE_FENCE_PATTERN.match(raw_line):
        return False, not in_fence, True
    return False, in_fence, in_fence


def _iter_scannable_lines(
    lines: list[str], is_markdown: bool
) -> Iterator[tuple[str, str]]:
    """Yield (line, stripped) pairs for the register checks to run."""
    in_fence = False
    in_frontmatter = is_markdown and lines[:1] == ["---"]
    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if is_markdown:
            in_frontmatter, in_fence, should_skip = _resolve_markdown_skip(
                raw_line, stripped, idx, in_frontmatter, in_fence
            )
            if should_skip:
                continue
        if (
            is_markdown
            and stripped
            and not COMMENT_LINE_PATTERN.match(raw_line)
        ):
            yield "# " + raw_line, stripped
        else:
            yield raw_line, stripped


class _CommentBlockTracker:
    """Accumulates a contiguous run of comment lines."""

    def __init__(self) -> None:
        self._words: list[str] = []
        self._which_that_flagged = False

    def clear(self) -> None:
        self._words = []
        self._which_that_flagged = False

    def validate(
        self, comment_body: str, stripped: str, is_markdown: bool = False
    ) -> list[str]:
        """Fold one more comment line into the block and return findings."""
        violations: list[str] = []
        self._words.append(comment_body.strip())
        block_text = " ".join(self._words)
        if WHICH_SENTENCE_INITIAL_PATTERN.search(block_text):
            violations.append(
                f"[{REMINDER}] possible sentence-initial 'Which' "
                f"with no antecedent: {block_text!r}"
            )
        if (
            not self._which_that_flagged
            and WHICH_WORD_PATTERN.search(block_text)
            and THAT_WORD_PATTERN.search(block_text)
        ):
            violations.append(
                f"[{REMINDER}] 'which' and 'that' both appear in "
                "the same comment block; consider using only one: "
                f"{block_text!r}"
            )
            self._which_that_flagged = True
        if not is_markdown and len(self._words) == MAX_COMMENT_BLOCK_LINES + 1:
            violations.append(
                f"[{VIOLATION}] comment block exceeds "
                f"{MAX_COMMENT_BLOCK_LINES} lines, starting near: "
                f"{stripped!r}"
            )
        return violations


def find_register_violations(text: str, is_markdown: bool = False) -> list[str]:
    """Return one tagged finding per mechanical register check in text."""
    violations: list[str] = []
    block = _CommentBlockTracker()
    for line, stripped in _iter_scannable_lines(text.splitlines(), is_markdown):
        violations.extend(_find_line_violations(line, stripped))
        if SEMICOLON_PATTERN.search(line):
            violations.append(
                f"[{VIOLATION}] semicolon joining two clauses: {stripped!r}"
            )
        if COMMENT_LINE_PATTERN.match(line) and stripped not in ("#", "//"):
            comment_body = COMMENT_LINE_PATTERN.sub("", line, count=1)
            violations.extend(
                _find_comment_body_violations(comment_body, stripped)
            )
            violations.extend(
                block.validate(comment_body, stripped, is_markdown=is_markdown)
            )
        else:
            block.clear()
    return violations


def render_register_message(violations: list[str]) -> str:
    """Render tagged findings as one VIOLATION section, one REMINDER section."""
    hard = [v for v in violations if v.startswith(f"[{VIOLATION}]")]
    soft = [v for v in violations if v.startswith(f"[{REMINDER}]")]
    sections = []
    if hard:
        listed = "\n".join(f"- {v}" for v in hard)
        sections.append(
            "Register VIOLATION DETECTED (mechanical check, not "
            "advisory): fix every line below in the file now, before "
            f"any other action.\n{listed}"
        )
    if soft:
        listed = "\n".join(f"- {v}" for v in soft)
        sections.append(
            "Register REMINDER (heuristic, needs a judgment call): "
            f"review every line below against 401(d)/(f) before the "
            f"next action.\n{listed}"
        )
    return "\n\n".join(sections)
