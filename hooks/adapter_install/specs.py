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


_STATIC_SPECS: tuple[AdapterSpec, ...] = (
    AdapterSpec(
        source=_AGENT_CRITERIA_SRC,
        dest=".agents/AGENTS.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=_AGENT_CRITERIA_SRC,
        dest=".gemini/GEMINI.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/CLAUDE.md",
        dest=".claude/CLAUDE.md",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/gate-check.py",
        dest=".claude/hooks/gate-check.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/gate_check.py",
        dest=".claude/hooks/gate_check.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/command_guards.py",
        dest=".claude/hooks/command_guards.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/post-write-review.py",
        dest=".claude/hooks/post-write-review.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/post_write_review.py",
        dest=".claude/hooks/post_write_review.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/register_rules.py",
        dest=".claude/hooks/register_rules.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/scenario_parser.py",
        dest=".claude/hooks/scenario_parser.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/gate-check.py",
        dest=".cursor/hooks/gate-check.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/gate_check.py",
        dest=".cursor/hooks/gate_check.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/command_guards.py",
        dest=".cursor/hooks/command_guards.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/post-write-review.py",
        dest=".cursor/hooks/post-write-review.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/post_write_review.py",
        dest=".cursor/hooks/post_write_review.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/register_rules.py",
        dest=".cursor/hooks/register_rules.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source=f"{_CLAUDE_HOOKS_DIR}/scenario_parser.py",
        dest=".cursor/hooks/scenario_parser.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source="hooks/adapters/cursor/stop-output-scan.py",
        dest=".cursor/hooks/stop-output-scan.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source="hooks/adapters/cursor/stop_output_scan.py",
        dest=".cursor/hooks/stop_output_scan.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source="hooks/adapters/cursor/skill-module-gate.py",
        dest=".cursor/hooks/skill-module-gate.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source="hooks/adapters/cursor/skill_module_gate.py",
        dest=".cursor/hooks/skill_module_gate.py",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source="hooks/adapters/cursor/hooks.json",
        dest=".cursor/hooks.json",
        mode=MODE_COPY,
    ),
    AdapterSpec(
        source="hooks/adapters/skills",
        dest=".agents/skills",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source="hooks/criteria",
        dest=".agents/criteria",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source="rules/ENGINEERING_PRINCIPLES.md",
        dest=".agents/ENGINEERING_PRINCIPLES.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/markdown.md",
        dest=".claude/lang_md.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/hcl.md",
        dest=".claude/lang_hcl.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/typescript.md",
        dest=".claude/lang_ts.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/ipynb.md",
        dest=".claude/lang_ipynb.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/yaml.md",
        dest=".claude/lang_yaml.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/golang.md",
        dest=".claude/lang_go.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/markdown.md",
        dest=".gemini/lang_md.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/hcl.md",
        dest=".gemini/lang_hcl.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/typescript.md",
        dest=".gemini/lang_ts.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/ipynb.md",
        dest=".gemini/lang_ipynb.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/yaml.md",
        dest=".gemini/lang_yaml.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=f"{_L2_DIR}/golang.md",
        dest=".gemini/lang_go.md",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(source="rules", dest=".grok/rules", mode=MODE_SYMLINK),
    AdapterSpec(source="skills", dest=DEST_GROK_SKILLS, mode=MODE_SYMLINK),
    AdapterSpec(source="hooks", dest=".grok/hooks", mode=MODE_SYMLINK),
    AdapterSpec(source="roles", dest=".grok/roles", mode=MODE_SYMLINK),
    AdapterSpec(
        source=_CONTEXTS_SRC,
        dest=".grok/contexts.toml",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=_CONTEXTS_SRC,
        dest=".claude/contexts.toml",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(
        source=_CONTEXTS_SRC,
        dest=".gemini/contexts.toml",
        mode=MODE_SYMLINK,
    ),
    AdapterSpec(source="skills", dest=DEST_GEMINI_SKILLS, mode=MODE_SYMLINK),
    AdapterSpec(
        source="hooks/adapters/antigravity/hooks.json",
        dest=".gemini/config/hooks.json",
        mode=MODE_TEMPLATE,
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
