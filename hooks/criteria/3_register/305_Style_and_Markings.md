# **§ 305. Style and Markings**

Lexical, symbol, connective, and referent prohibitions across written artifacts derive from § 302. Dialogue follows § 301. Code comment lifecycle follows § 304. Translation follows § 110.

- **(a) Normative Skeleton and Technical Document Scope**：
    - Every tracked file in the criteria source repository MUST satisfy the clauses mapped to the path glob of that file.
    - Normative English specifications MUST follow IETF [RFC 7322](https://www.rfc-editor.org/rfc/rfc7322) with [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) keywords (`MUST`, `MUST NOT`, `SHOULD`, `SHOULD NOT`, `MAY`) on an [ISO/IEC Directives Part 2](https://www.iso.org/sites/directives/current/part2/index.xhtml) requirements skeleton in impersonal indicative mood.
    - Every bound term MUST receive a single definition sentence immediately before the rule using that term.
    - Non normative prose, code comments, and commit messages MUST NOT force RFC 2119 keywords.
    - A technical architecture document MUST state only the settled design (current constraint, chosen path, and associated cost) as self contained fact understandable without conversation history or review rebuttal narration. Theory derivations and full mechanism walkthroughs MUST reside in narrative files or runbooks.
- **(b) English Syntactic Constraints**：Clause (b) governs technical documentation, MR/PR descriptions, code comments, and commit messages.
    - **Single Claim Sentence**：Each sentence (`[^。.\n]+[.。]`, ending in `.` or `。` without internal newlines) MUST express one testable requirement in normative text or one complete claim in non normative prose, together with any dependent purpose, cause, condition, or direct participial consequence.
    - **Prohibition of Event Welding and Forced Punctuation**：Attaching a second independent event via coordinated verbs, `while` adjuncts, unrelated participial clauses, semicolons, or sentence joining colons is prohibited.
    - **Paragraph Cohesion**：Each paragraph MUST treat one topic through explicit noun continuity across sentences. `Additionally` is prohibited. `Furthermore` and `Consequently` MAY only open a new sentence.
    - **Register and Negation**：Standard formal American English technical writing is required without Chinglish or colloquialisms. Finite main clauses MUST negate verbs with `does not` or `do not` rather than placing a bare `no` before an object. Non finite participial phrases (such as `with no diagnostic`) MAY retain bare `no`.
    - **Preposition Placement**：Clause final stranded prepositions are prohibited. Clause final preposition avoidance takes priority over competing fluency preferences within clause (b) through formal relative (`in which`) or passive rewriting.
    - **Relative Clauses and `that`**：Relative clauses MUST retain an explicit `which`, `in which`, or `whose` without relative pronoun elision and without relative `that`. The token `that` is permitted solely as a noun clause complementizer, an immediate demonstrative determiner (`that symlink`), a backticked literal, or a verbatim quotation.
    - **`since` Versus `because`**：`since` MUST introduce existing stative or passive conditions (`is`, `are`, `has been`). `because` MUST introduce dynamic actions. A comma precedes `since` only after an enumeration or coordinated clauses.
- **(c) Markings and Bilingual Glossing**：
    - Hyphenated compounds in running prose are prohibited outside backticked identifiers, `$` math spans, and `mermaid` fences (`allow list`, not `allow-list`).
    - Parentheses MAY contain brief markers or glosses (`e.g.`, `i.e.`, `such as`) and MUST NOT wrap a standalone sentence. Colons MAY introduce lists, examples, definitions, or URL prefixes and MUST NOT join independent clauses.
    - In Chinese technical documents, first introduction of an English term requiring a gloss MUST use full width parentheses `English（中文）` with explicit sense disambiguation when polysemous. Subsequent occurrences of that term MUST use bare English without repeating the gloss.
