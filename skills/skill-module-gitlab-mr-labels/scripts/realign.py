#!/usr/bin/env python3
"""Apply layer supplied merge request label tables through glab."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from glab import list_merge_requests
from glab import run_glab
from labels import compute_labels
from labels import label_names
from labels import project_path
from labels import validate_tables


def fail(error: str) -> dict[str, Any]:
    """Return a failed GitlabMrLabelResult body."""
    return {
        "ok": False,
        "error": error,
        "mode": None,
        "total": 0,
        "noop": 0,
        "changed": 0,
        "applied": 0,
        "failed": [],
        "changes": [],
    }


def _emit_json_result(result: dict[str, Any], exit_code: int) -> int:
    """Write result JSON to stdout and return exit_code."""
    json.dump(result, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return exit_code


def _load_validated_config(payload_path: Path) -> dict[str, Any] | str:
    """Load and validate payload fields, returning an error or config."""
    cfg = json.loads(payload_path.read_text(encoding="utf-8"))
    mode = cfg.get("mode")
    group = cfg.get("group")
    tables = cfg.get("tables")
    if (
        mode not in {"dry-run", "apply"}
        or not group
        or not isinstance(tables, dict)
    ):
        return "mode, group, or tables missing"
    table_error = validate_tables(tables)
    if table_error:
        return table_error
    return cfg


def _compute_mr_changes(
    listed: list[dict[str, Any]],
    tables: dict[str, Any],
    only_if_changed: bool,
    allow_clear: bool,
) -> tuple[list[dict[str, Any]], int] | str:
    """Compute label diffs for listed MRs or return an error string."""
    changes: list[dict[str, Any]] = []
    noop = 0
    for mr in listed:
        old = sorted(label_names(mr.get("labels")))
        path = project_path(mr)
        try:
            new = compute_labels(mr.get("title") or "", old, path, tables)
        except (ValueError, KeyError, TypeError) as exc:
            return f"label tables: {exc}"
        if (only_if_changed and old == new) or (not new and not allow_clear):
            noop += 1
            continue
        changes.append(
            {
                "project_id": mr.get("project_id"),
                "iid": mr.get("iid"),
                "path": path,
                "title": mr.get("title"),
                "web_url": mr.get("web_url"),
                "old": old,
                "new": new,
            }
        )
    return changes, noop


def _apply_mr_changes(
    changes: list[dict[str, Any]], sleep_s: float
) -> tuple[int, list[dict[str, str]]]:
    """PUT computed labels for each MR change and report progress."""
    applied = 0
    failed: list[dict[str, str]] = []
    for index, row in enumerate(changes, 1):
        ident = f"{row['path']}!{row['iid']}"
        value = ",".join(row["new"])
        proc = run_glab(
            [
                "api",
                "--method",
                "PUT",
                f"projects/{row['project_id']}/merge_requests/{row['iid']}",
                "-f",
                f"labels={value}",
            ]
        )
        if proc.returncode == 0:
            applied += 1
        else:
            err = (proc.stderr or proc.stdout or "")[:500]
            failed.append({"id": ident, "error": err})
            print(f"# FAIL {ident}", file=sys.stderr, flush=True)
        if index % 20 == 0 or index == len(changes):
            print(
                f"# progress {index}/{len(changes)} "
                f"applied={applied} fail={len(failed)}",
                file=sys.stderr,
                flush=True,
            )
        time.sleep(sleep_s)
    return applied, failed


def main() -> int:
    """Read payload_path, compute changes, optionally PUT labels."""
    if len(sys.argv) != 2:
        return _emit_json_result(fail("payload_path missing"), 1)
    cfg = _load_validated_config(Path(sys.argv[1]))
    if isinstance(cfg, str):
        return _emit_json_result(fail(cfg), 1)
    auth = run_glab(["auth", "status"])
    if auth.returncode != 0:
        return _emit_json_result(
            fail(auth.stderr or "glab auth status failed"), 1
        )
    listed = list_merge_requests(
        cfg["group"], bool(cfg.get("include_subgroups", True))
    )
    if isinstance(listed, str):
        return _emit_json_result(fail(listed), 1)
    computed = _compute_mr_changes(
        listed,
        cfg["tables"],
        bool(cfg.get("only_if_changed", True)),
        bool(cfg.get("allow_clear", False)),
    )
    if isinstance(computed, str):
        return _emit_json_result(fail(computed), 1)
    changes, noop = computed
    applied, failed = (
        _apply_mr_changes(changes, float(cfg.get("sleep_s", 0.25)))
        if cfg["mode"] == "apply"
        else (0, [])
    )
    result = {
        "ok": len(failed) == 0,
        "error": None if not failed else f"{len(failed)} apply failures",
        "mode": cfg["mode"],
        "total": len(listed),
        "noop": noop,
        "changed": len(changes),
        "applied": applied,
        "failed": failed,
        "changes": changes,
    }
    return _emit_json_result(result, 0 if result["ok"] else 1)


if __name__ == "__main__":
    raise SystemExit(main())
