"""TDD green-transition authorization parsing and replay protection."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from engineering_principles.runtime.config import GREEN_AUTH_RE
from engineering_principles.runtime.config import GREEN_NEGATION_RE
from engineering_principles.runtime.config import GREEN_QUESTION_RE
from engineering_principles.runtime.config import QUOTED_SPAN_RE
from engineering_principles.runtime.state import load_state
from engineering_principles.runtime.state import persist_state
from engineering_principles.tdd import KEY_LINT_VERIFIED
from engineering_principles.tdd import KEY_PROD_MUTATED_IN_GREEN
from engineering_principles.tdd import KEY_STAGE
from engineering_principles.tdd import KEY_TESTS_PASSED_IN_GREEN
from engineering_principles.tdd import STAGE_GREEN_AUTHORIZED
from engineering_principles.tdd import STAGE_IDLE
from engineering_principles.tdd import STAGE_RED_PENDING
from engineering_principles.tdd import STAGE_RED_VERIFIED


def is_affirmative_green_authorization(prompt: str) -> bool:
    """Return True if prompt affirms green transition outside quotes."""
    if not prompt or not prompt.strip():
        return False
    unquoted = QUOTED_SPAN_RE.sub(" ", prompt)
    clauses = re.split(r"(?<=[？?。\n!！;；,，])\s*", unquoted)
    for clause in clauses:
        text = clause.strip()
        if not text or not GREEN_AUTH_RE.search(text):
            continue
        if GREEN_NEGATION_RE.search(text) or GREEN_QUESTION_RE.search(text):
            continue
        return True
    return False


def _compute_auth_key(prompt: str, turn_key: str) -> str:
    """Compute a stable deduplication key for one owner authorization."""
    if turn_key:
        return turn_key
    digest = hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()[:16]
    return f"raw:{digest}"


def record_tdd_prompt_authorization(
    payload: dict[str, Any], prompt: str, *, turn_key: str = ""
) -> bool:
    """Record owner green authorization when affirmative and unconsumed."""
    if not is_affirmative_green_authorization(prompt):
        return False
    state = load_state(payload)
    stage = state.get(KEY_STAGE, STAGE_IDLE)
    if stage not in {STAGE_RED_VERIFIED, STAGE_RED_PENDING}:
        return False
    auth_key = _compute_auth_key(prompt, turn_key)
    consumed = [str(item) for item in state.get("tdd_consumed_auth_keys", [])]
    if auth_key in consumed:
        return False
    state[KEY_STAGE] = STAGE_GREEN_AUTHORIZED
    state[KEY_TESTS_PASSED_IN_GREEN] = False
    state[KEY_LINT_VERIFIED] = False
    state[KEY_PROD_MUTATED_IN_GREEN] = False
    consumed.append(auth_key)
    state["tdd_consumed_auth_keys"] = consumed[-20:]
    persist_state(payload, state)
    return True
