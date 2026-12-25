"""Pure label-set computation from layer-supplied tables."""

from __future__ import annotations

import re
from typing import Any


def label_names(raw: Any) -> list[str]:
    """Return label name strings from a GitLab API labels field."""
    if not raw:
        return []
    if isinstance(raw[0], dict):
        return [str(item.get("name")) for item in raw if item.get("name")]
    return [str(item) for item in raw]


def project_path(mr: dict[str, Any]) -> str:
    """Return group/repo from a merge request web_url path."""
    from urllib.parse import urlsplit

    url = mr.get("web_url") or ""
    path = urlsplit(url).path
    return path.split("/-/merge_requests/")[0].lstrip("/")


def validate_tables(cfg: dict[str, Any]) -> str | None:
    """Return an error when mapping tables cannot be used."""
    allowlist = cfg.get("allowlist")
    if not isinstance(allowlist, list) or not allowlist:
        return "tables.allowlist missing"
    for item in cfg.get("area_patterns") or []:
        if not isinstance(item, dict):
            return "tables.area_patterns needs pattern and label"
        pattern = item.get("pattern")
        if not item.get("label") or not isinstance(pattern, str):
            return "tables.area_patterns needs pattern and label"
        try:
            re.compile(pattern)
        except re.error as exc:
            return f"tables.area_patterns invalid regex: {exc}"
    return None


def _parse_conventional_header(
    title: str, type_from_conv: dict[str, str]
) -> tuple[str | None, str, bool]:
    """Parse conventional-commit prefix into (conv_type, scope, bang)."""
    if not type_from_conv:
        return None, "", False
    keys = sorted(type_from_conv, key=len, reverse=True)
    pattern = (
        r"^(?P<type>"
        + "|".join(re.escape(k) for k in keys)
        + r")(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?:\s"
    )
    match = re.match(pattern, title.strip(), re.I)
    if not match:
        return None, "", False
    return (
        match.group("type").lower(),
        match.group("scope") or "",
        bool(match.group("bang")),
    )


def _derive_type_labels(
    conv_type: str | None,
    bang: bool,
    current: list[str],
    allowlist: set[str],
    type_from_conv: dict[str, str],
    cfg: dict[str, Any],
) -> set[str]:
    """Return type:: labels implied by commit header or existing labels."""
    if conv_type is not None:
        labels = {type_from_conv[conv_type]}
        bang_adds = cfg.get("bang_adds")
        if bang and bang_adds:
            labels.add(bang_adds)
        return labels
    for name in current:
        if name.startswith("type::") and name in allowlist:
            return {name}
    return set()


def _resolve_area_label(
    blob: str,
    current: list[str],
    allowlist: set[str],
    path: str,
    cfg: dict[str, Any],
) -> str | None:
    """Resolve the single area:: label using patterns, current, or repo map."""
    for item in cfg.get("area_patterns") or []:
        if re.search(item["pattern"], blob, re.I):
            return item["label"]
    for name in current:
        if name.startswith("area::") and name in allowlist:
            return name
    old_area = cfg.get("old_area") or {}
    for name in current:
        if name in old_area:
            return old_area[name]
    return (cfg.get("repo_area") or {}).get(path)


def _derive_retained_labels(
    current: list[str],
    allowlist: set[str],
    keep_exact: set[str],
    accepted: set[str],
    cfg: dict[str, Any],
) -> set[str]:
    """Return kept exact, kept prefix, and renamed labels from current."""
    keep_prefixes = list(cfg.get("keep_prefixes") or [])
    rename = cfg.get("rename") or {}
    retained: set[str] = set()
    for name in current:
        if name in keep_exact:
            retained.add(name)
        if name in allowlist and any(
            name.startswith(prefix) for prefix in keep_prefixes
        ):
            retained.add(name)
        if name in rename:
            target = rename[name]
            if target not in accepted:
                raise ValueError(f"rename target not in allowlist: {target}")
            retained.add(target)
    return retained


def compute_labels(
    title: str,
    current: list[str],
    path: str,
    cfg: dict[str, Any],
) -> list[str]:
    """Return the desired label set using only tables in cfg."""
    allowlist = set(cfg.get("allowlist") or [])
    if not allowlist:
        raise ValueError("tables.allowlist missing")
    keep_exact = set(cfg.get("keep_exact") or [])
    accepted = allowlist | keep_exact
    type_from_conv = {
        k.lower(): v for k, v in (cfg.get("type_from_conv") or {}).items()
    }
    conv_type, scope, bang = _parse_conventional_header(title, type_from_conv)
    out = _derive_type_labels(
        conv_type, bang, current, allowlist, type_from_conv, cfg
    )
    area = _resolve_area_label(
        f"{scope} {title}", current, allowlist, path, cfg
    )
    if area:
        out.add(area)
    haystack = f"{title} {scope} {' '.join(current)}".lower()
    for item in cfg.get("title_contains") or []:
        if item["needle"].lower() in haystack:
            out.add(item["add"])
    out.update(
        _derive_retained_labels(current, allowlist, keep_exact, accepted, cfg)
    )
    return sorted(name for name in out if name in accepted)
