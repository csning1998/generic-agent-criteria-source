"""Test-Driven Development (TDD) gate subpackage (§ 202)."""

from __future__ import annotations


STAGE_IDLE = "idle"
STAGE_RED_PENDING = "red_pending_verification"
STAGE_RED_VERIFIED = "red_verified"
STAGE_GREEN_AUTHORIZED = "green_authorized"
STAGE_GREEN_VERIFIED = "green_verified"

KEY_STAGE = "tdd_stage"
KEY_MODIFIED_TESTS = "tdd_modified_tests"
KEY_LINT_VERIFIED = "tdd_lint_verified"
KEY_TESTS_PASSED_IN_GREEN = "tdd_tests_passed_in_green"
KEY_PROD_MUTATED_IN_GREEN = "tdd_prod_mutated_in_green"
KEY_PENDING_COMMANDS = "tdd_pending_commands"
