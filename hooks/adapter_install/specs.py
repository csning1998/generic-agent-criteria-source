"""Static and dynamic AdapterSpec definitions and path allow-list checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from adapter_install.cursor_mdc import load_cursor_scenarios


MODE_SYMLINK = "symlink"
MODE_COPY = "copy"
MODE_CURSOR_MDC = "cursor-mdc"
MODE_TEMPLATE = "template"
DEST_GROK_SKILLS = ".grok/skills"
DEST_GEMINI_SKILLS = ".gemini/config/skills"
BLOCKED_DRIFT_STATUSES = frozenset(
    {
        "regular-differs",
        "source-missing",
        "dest-escapes",
        "unexpected-type",
        "skill-name-conflict",
    }
)
# Future GitHub Copilot support belongs under a dedicated adapters/copilot/
# package and .github/hooks/ allow-list prefix without cross-importing other
# adapters or sharing .claude/settings.json hooks.
_ALLOWED_PREFIXES = (
    ".agents/",
    ".claude/",
    ".gemini/",
    ".grok/",
    ".cursor/",
)
_PROTECTED_REL = (".claude", ".agents", ".gemini", ".grok", ".cursor")
_CONTEXTS_SRC = "config/contexts.toml"
_AGENT_CRITERIA_SRC = "rules/AGENT_CRITERIA.md"
_CLAUDE_HOOKS_DIR = "hooks/adapters/claude"
_L2_DIR = "hooks/criteria/4_L2-trigger"


@dataclass(frozen=True)
class AdapterSpec:
    """One allow-listed adapter mapping."""

    source: str
    dest: str
    mode: str
    scenario_id: str | None = None


_CLAUDE_HOOK_FILES = (
    "gate-check.py",
    "gate_check.py",
    "command_guards.py",
    "shell_guards.py",
    "envelope.py",
    "post-write-review.py",
    "post_write_review.py",
    "register_rules.py",
    "scenario_parser.py",
)
_CURSOR_HOOK_FILES = (
    "stop-output-scan.py",
    "stop_output_scan.py",
    "skill-module-gate.py",
    "skill_module_gate.py",
)
_L2_SYMLINK_PAIRS = (
    ("markdown.md", "lang_md.md"),
    ("hcl.md", "lang_hcl.md"),
    ("typescript.md", "lang_ts.md"),
    ("ipynb.md", "lang_ipynb.md"),
    ("yaml.md", "lang_yaml.md"),
    ("golang.md", "lang_go.md"),
)

_STATIC_SPECS: tuple[AdapterSpec, ...] = (
    AdapterSpec(_AGENT_CRITERIA_SRC, ".agents/AGENTS.md", MODE_SYMLINK),
    AdapterSpec(_AGENT_CRITERIA_SRC, ".gemini/GEMINI.md", MODE_SYMLINK),
    AdapterSpec(
        f"{_CLAUDE_HOOKS_DIR}/CLAUDE.md", ".claude/CLAUDE.md", MODE_COPY
    ),
    *(
        AdapterSpec(
            f"{_CLAUDE_HOOKS_DIR}/{name}", f"{prefix}/{name}", MODE_COPY
        )
        for prefix in (".claude/hooks", ".cursor/hooks")
        for name in _CLAUDE_HOOK_FILES
    ),
    *(
        AdapterSpec(
            f"hooks/adapters/cursor/{name}",
            f".cursor/hooks/{name}",
            MODE_COPY,
        )
        for name in _CURSOR_HOOK_FILES
    ),
    AdapterSpec(
        "hooks/adapters/cursor/hooks.json", ".cursor/hooks.json", MODE_COPY
    ),
    AdapterSpec("hooks/adapters/skills", ".agents/skills", MODE_SYMLINK),
    AdapterSpec("hooks/criteria", ".agents/criteria", MODE_SYMLINK),
    AdapterSpec(
        "rules/ENGINEERING_PRINCIPLES.md",
        ".agents/ENGINEERING_PRINCIPLES.md",
        MODE_SYMLINK,
    ),
    *(
        AdapterSpec(f"{_L2_DIR}/{src}", f"{prefix}/{dst}", MODE_SYMLINK)
        for prefix in (".claude", ".gemini")
        for src, dst in _L2_SYMLINK_PAIRS
    ),
    AdapterSpec("rules", ".grok/rules", MODE_SYMLINK),
    AdapterSpec("skills", DEST_GROK_SKILLS, MODE_SYMLINK),
    AdapterSpec("hooks", ".grok/hooks", MODE_SYMLINK),
    AdapterSpec("roles", ".grok/roles", MODE_SYMLINK),
    AdapterSpec(_CONTEXTS_SRC, ".grok/contexts.toml", MODE_SYMLINK),
    AdapterSpec(_CONTEXTS_SRC, ".claude/contexts.toml", MODE_SYMLINK),
    AdapterSpec(_CONTEXTS_SRC, ".gemini/contexts.toml", MODE_SYMLINK),
    AdapterSpec("skills", DEST_GEMINI_SKILLS, MODE_SYMLINK),
    AdapterSpec(
        "hooks/adapters/antigravity/hooks.json",
        ".gemini/config/hooks.json",
        MODE_TEMPLATE,
    ),
)


def resolve_grok_root() -> Path:
    """Return the repository root that contains this package."""
    return Path(__file__).resolve().parents[2]


def _derive_cursor_specs(grok_root: Path) -> tuple[AdapterSpec, ...]:
    """Load Cursor `.mdc` specs from the language dispatch table."""
    return tuple(
        AdapterSpec(
            source=rel,
            dest=f".cursor/rules/lang-{parsed.scenario_id}.mdc",
            mode=MODE_CURSOR_MDC,
            scenario_id=parsed.scenario_id,
        )
        for rel, parsed in load_cursor_scenarios(grok_root)
    )


SPECS: tuple[AdapterSpec, ...] = _STATIC_SPECS + _derive_cursor_specs(
    resolve_grok_root()
)
SORTED_SPECS: tuple[AdapterSpec, ...] = tuple(
    sorted(SPECS, key=lambda spec: spec.dest)
)


def _extract_spec_dests() -> frozenset[str]:
    return frozenset(spec.dest for spec in SPECS)


def validate_dest_rel(dest_rel: str) -> None:
    """Reject a dest path that is outside the SPECS allow-list."""
    if dest_rel in _PROTECTED_REL:
        raise ValueError(f"protected dest {dest_rel}")
    if dest_rel != Path(dest_rel).as_posix():
        raise ValueError(f"non-posix dest {dest_rel}")
    if dest_rel.startswith(("/", "~")):
        raise ValueError(f"absolute dest {dest_rel}")
    parts = Path(dest_rel).parts
    if ".." in parts or parts[0] == "/":
        raise ValueError(f"dest escapes home {dest_rel}")
    if not dest_rel.startswith(_ALLOWED_PREFIXES):
        raise ValueError(f"dest prefix not allowed {dest_rel}")
    if dest_rel not in _extract_spec_dests():
        raise ValueError(f"dest not in allow-list {dest_rel}")


def _validate_specs() -> None:
    for spec in SPECS:
        if spec.mode not in (
            MODE_SYMLINK,
            MODE_COPY,
            MODE_CURSOR_MDC,
            MODE_TEMPLATE,
        ):
            raise ValueError(f"unknown mode {spec.mode}")
        validate_dest_rel(spec.dest)
        if spec.mode in (
            MODE_COPY,
            MODE_CURSOR_MDC,
            MODE_TEMPLATE,
        ) and spec.dest.endswith("/"):
            raise ValueError(f"copy dest is a directory {spec.dest}")
        if spec.mode == MODE_CURSOR_MDC:
            if not spec.scenario_id:
                raise ValueError("cursor spec is missing scenario_id")
            expected_dest = f".cursor/rules/lang-{spec.scenario_id}.mdc"
            if spec.dest != expected_dest:
                raise ValueError(f"cursor dest mismatch {spec.dest}")


_validate_specs()


def resolve_source(grok_root: Path, spec: AdapterSpec) -> Path:
    """Return the source path under grok_root."""
    return grok_root.joinpath(*Path(spec.source).parts)


def resolve_dest(home: Path, spec: AdapterSpec) -> Path:
    """Return the dest path under home."""
    return home.joinpath(*Path(spec.dest).parts)
