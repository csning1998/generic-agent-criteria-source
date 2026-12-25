"""CLI argument parsing helpers for resolve-context-docs."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


USAGE = (
    "usage: resolve-context-docs.py "
    "(--context ID | --socket ID) [--config PATH] [--workspace-root PATH]"
)
_CLI_VALUE_FLAGS = frozenset(
    {"--config", "--context", "--socket", "--workspace-root"}
)


def _extract_cli_flag_values(args: list[str]) -> dict[str, str] | None:
    """Parse CLI flag-value pairs, returning None on invalid syntax."""
    values: dict[str, str] = {}
    index = 0
    while index < len(args):
        flag = args[index]
        if flag not in _CLI_VALUE_FLAGS or index + 1 >= len(args):
            return None
        values[flag] = args[index + 1]
        index += 2
    return values


def parse_cli_arguments(
    args: list[str],
    criteria_root: Path,
    resolve_catalog: Callable[[Path, Path | None], Path],
) -> tuple[Path, str, str] | str:
    """Return config path, mode, and id, or a usage error."""
    values = _extract_cli_flag_values(args)
    if values is None:
        return USAGE
    context_id = values.get("--context", "")
    socket_id = values.get("--socket", "")
    if bool(context_id.strip()) == bool(socket_id.strip()):
        return USAGE
    raw_ws = values.get("--workspace-root")
    workspace_root = Path(raw_ws).expanduser().resolve() if raw_ws else None
    raw_cfg = values.get("--config")
    config = (
        Path(raw_cfg)
        if raw_cfg is not None
        else resolve_catalog(criteria_root, workspace_root)
    )
    if context_id.strip():
        return config, "context", context_id
    return config, "socket", socket_id
