"""Tests split from tests/test_module_stateless.py."""

from __future__ import annotations

import time
from contextlib import redirect_stderr
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import pytest
from engineering_principles.dispatch import intercept_post_tool_use
from engineering_principles.dispatch import intercept_pre_tool_use
from engineering_principles.dispatch import intercept_stop
from engineering_principles.gates.stateless import extract_shell_write_payloads
from engineering_principles.runtime.state import load_state
from stateless_support import _UUID
from stateless_support import _bash_payload
from stateless_support import _resolved_module
from stateless_support import _session_env


def test_intercept_pre_tool_use_bash_test_file_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test file may mention skill-module paths and UUIDs."""
    _session_env(tmp_path, monkeypatch)
    payload = _bash_payload(
        tmp_path,
        "cat > tests/test_module_stateless.py <<'EOF'\n"
        f"path = 'skills/skill-module-demo/SKILL.md'\n"
        f"uuid = '{_UUID}'\n"
        "EOF\n",
    )
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    assert code == 0


def test_intercept_pre_tool_use_quoted_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An echo payload redirected into a skill-module file is scanned."""
    _session_env(tmp_path, monkeypatch)
    payload = _bash_payload(
        tmp_path,
        f"echo '{_UUID}' > 'skills/skill-module-demo/SKILL.md'\n",
    )
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    assert code == 2
    assert "MUST be stateless" in buf.getvalue()


def test_intercept_pre_tool_use_command_comment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A UUID in a shell comment is not prospective file text."""
    _session_env(tmp_path, monkeypatch)
    payload = _bash_payload(
        tmp_path,
        f"echo dirty > 'skills/skill-module-demo/SKILL.md'\n# {_UUID}\n",
    )
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    assert code == 0
    assert "MUST be stateless" not in buf.getvalue()


def test_intercept_pre_tool_use_tee_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tee target on a skill-module path is a write."""
    _session_env(tmp_path, monkeypatch)
    payload = _bash_payload(
        tmp_path,
        f"printf '%s\\n' '{_UUID}' | "
        "tee skills/skill-module-demo/SKILL.md >/dev/null\n",
    )
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    assert code == 2
    assert "MUST be stateless" in buf.getvalue()


def test_intercept_pre_tool_use_heredoc_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A heredoc body is a scan blob for the redirect target."""
    _session_env(tmp_path, monkeypatch)
    payload = _bash_payload(
        tmp_path,
        "cat > skills/skill-module-demo/SKILL.md <<'EOF'\n"
        '{"type_from_conv": {"feat": "type::feature"}}\n'
        "EOF\n",
    )
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    assert code == 2
    assert "mapping table" in buf.getvalue()


def test_intercept_pre_tool_use_sed_i_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sed -i script that inserts a UUID is denied."""
    _session_env(tmp_path, monkeypatch)
    payload = _bash_payload(
        tmp_path,
        f"sed -i 's/foo/{_UUID}/' skills/skill-module-demo/SKILL.md",
    )
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    assert code == 2
    assert "MUST be stateless" in buf.getvalue()


def test_intercept_pre_tool_use_cp_dest_without_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cp records a dest. A UUID elsewhere in the command is not file text."""
    _session_env(tmp_path, monkeypatch)
    payload = _bash_payload(
        tmp_path,
        f"rg {_UUID} notes.md && cp notes.md skills/skill-module-demo/SKILL.md",
    )
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_pre_tool_use(payload)
    assert code == 0
    assert "MUST be stateless" not in buf.getvalue()


def test_intercept_post_tool_use_outside_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PostToolUse does not record a skill-module path outside workspace."""
    _session_env(tmp_path, monkeypatch)
    payload = {
        "hookEventName": "PostToolUse",
        "sessionId": "stateless-session",
        "workspaceRoot": str(tmp_path),
        "cwd": str(tmp_path),
        "toolName": "write",
        "toolInput": {
            "file_path": "/tmp/skill-module-outside/SKILL.md",
            "content": f"url = {_UUID}\n",
        },
    }
    assert intercept_post_tool_use(payload) == 0
    state = load_state(payload)
    assert state.get("skill_module_writes") == []


def test_intercept_post_tool_use_cp_dest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PostToolUse records a cp destination under a skill-module path."""
    _session_env(tmp_path, monkeypatch)
    dest = tmp_path / "skills/skill-module-demo/SKILL.md"
    dest.parent.mkdir(parents=True)
    dest.write_text("url = collection://<from locate>\n", encoding="utf-8")
    payload = {
        "hookEventName": "PostToolUse",
        "sessionId": "stateless-session",
        "workspaceRoot": str(tmp_path),
        "cwd": str(tmp_path),
        "toolName": "run_terminal_command",
        "toolInput": {
            "command": "cp notes.md skills/skill-module-demo/SKILL.md",
        },
    }
    assert intercept_post_tool_use(payload) == 0
    state = load_state(payload)
    writes = state.get("skill_module_writes") or []
    assert _resolved_module(tmp_path) in writes


def test_intercept_stop_blocks_dirty_recorded_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a write, Stop blocks until the on-disk module is clean."""
    _session_env(tmp_path, monkeypatch)
    target = tmp_path / "skills/skill-module-demo/SKILL.md"
    target.parent.mkdir(parents=True)
    target.write_text(f"url = {_UUID}\n", encoding="utf-8")
    post = {
        "hookEventName": "PostToolUse",
        "sessionId": "stateless-session",
        "workspaceRoot": str(tmp_path),
        "cwd": str(tmp_path),
        "toolName": "write",
        "toolInput": {"file_path": str(target), "content": target.read_text()},
        "reason": "end_turn",
    }
    err = StringIO()
    with redirect_stderr(err):
        assert intercept_post_tool_use(post) == 0
    assert "MUST be stateless" in err.getvalue()

    stop = {
        "hookEventName": "Stop",
        "sessionId": "stateless-session",
        "workspaceRoot": str(tmp_path),
        "cwd": str(tmp_path),
        "reason": "end_turn",
    }
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_stop(stop)
    assert code == 2
    assert "Rewrite" in buf.getvalue()

    target.write_text("url = collection://<from locate>\n", encoding="utf-8")
    buf = StringIO()
    with redirect_stdout(buf):
        code = intercept_stop(stop)
    assert code == 0
    assert buf.getvalue().strip() == ""


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("echo -n  some-text >> out.md", ["some-text"]),
        ("printf '%s' some-text | tee out.md", ["'%s' some-text"]),
    ],
)
def test_extract_shell_write_payloads_strips_echo_and_printf_bodies(
    command: str, expected: list[str]
) -> None:
    """An echo or printf body ends before the first redirect or pipe."""
    assert extract_shell_write_payloads(command) == expected


@pytest.mark.parametrize("head", ["echo", "printf"])
def test_extract_shell_write_payloads_scans_long_whitespace_linearly(
    head: str,
) -> None:
    """A long whitespace run without a redirect returns without backtracking."""
    started = time.perf_counter()
    assert extract_shell_write_payloads(head + " " * 3000 + "x") == []
    assert time.perf_counter() - started < 1.0


def test_intercept_stop_session_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Session-end Stop fires are observe-only."""
    _session_env(tmp_path, monkeypatch)
    assert (
        intercept_stop(
            {
                "hookEventName": "Stop",
                "sessionId": "stateless-session",
                "workspaceRoot": str(tmp_path),
                "reason": "shutdown",
            }
        )
        == 0
    )
