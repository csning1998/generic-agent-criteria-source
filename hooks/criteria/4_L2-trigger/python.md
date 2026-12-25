# **Python (`*.py`) Specific Standards**

- **(a) Applicable Scope**：Includes `*.py`, both production modules and `test_*.py` / `*_test.py` test files.
- **(b) Formatting, Typing, and Static Checks**：
    - Every Python production and test function MUST stay at or below cognitive complexity 15 (matching SonarQube `python:S3776`), even when complexity checks are not enabled in the repository linter configuration.
    - Project-configured formatters (`ruff format --check`), linters (`ruff check`), and type checkers (`mypy`, `pyright`) MUST report zero findings, and automated cognitive-complexity verification MUST pass locally before a change is considered complete.
- **(c) Decomposition and Testing**：
    - A Python function with nested branches, sequential validation guards, or multi-step orchestration MUST extract cohesive single-purpose helpers and use early returns rather than deep nesting.
    - A `pytest` or `unittest` function with multi-step fixture setup or more than three sequential assertion or verification blocks MUST extract `@pytest.fixture` or helper functions (separating arrange, act, and assert) instead of stacking setup and assertions inside one test body.
