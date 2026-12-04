# migrate_gate_hooks.py (gate-standalone 6.2): hook commands move from the
# engine's gate/ to the gate checkout and the engine's hooks/, and back.

import json
from pathlib import Path

import migrate_gate_hooks as m
import pytest

HOME = Path("/srv/op")
ENGINE = HOME / "repo/agents/retinue"
GATE = HOME / "repo/agents/retinue-gate"


def cmd(path: str) -> str:
    return f'python3 "{path}"'


OLD = {
    "hooks": {
        "PreToolUse": [
            {"matcher": "Bash|mcp__.*", "hooks": [
                {"type": "command", "command": cmd("$HOME/repo/agents/retinue/gate/guard_external_writes.py")},
                {"type": "command", "command": cmd("$HOME/repo/agents/retinue/gate/guard_secrets.py")},
            ]},
        ],
        "UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": cmd("$HOME/repo/agents/retinue/gate/record_approval.py")},
        ]}],
        "SessionStart": [{"hooks": [
            {"type": "command", "command": cmd("$HOME/repo/agents/retinue/gate/persona.py")},
            {"type": "command", "command": cmd("$HOME/repo/agents/retinue/gate/session_context.py")},
        ]}],
    },
    "permissions": {"allow": ["Read"]},
}  # fmt: skip


def commands(data: dict) -> list:
    return [
        h["command"] for gs in data["hooks"].values() for g in gs for h in g["hooks"]
    ]


@pytest.fixture
def pairs():
    return m.rules(ENGINE, GATE, HOME), m.reverse_rules(ENGINE, GATE, HOME)


def test_apply_points_guards_at_the_gate_and_engine_hooks_at_hooks(pairs):
    text, count = m.rewrite(json.dumps(OLD, indent=2), pairs[0])
    assert count == 5
    assert commands(json.loads(text)) == [
        cmd("$HOME/repo/agents/retinue-gate/gate/guard_external_writes.py"),
        cmd("$HOME/repo/agents/retinue-gate/gate/guard_secrets.py"),
        cmd("$HOME/repo/agents/retinue-gate/gate/record_approval.py"),
        cmd("$HOME/repo/agents/retinue/hooks/persona.py"),
        cmd("$HOME/repo/agents/retinue/hooks/session_context.py"),
    ]


def reverted(text: str) -> str:
    """OLD as a revert leaves it: guards back in gate/, engine hooks in hooks/."""
    for name in m.ENGINE_HOOKS:
        text = text.replace(f"retinue/gate/{name}.py", f"retinue/hooks/{name}.py")
    return text


def test_apply_is_idempotent_and_revert_keeps_the_engine_hooks(pairs):
    original = json.dumps(OLD, indent=2)
    once, _ = m.rewrite(original, pairs[0])
    twice, count = m.rewrite(once, pairs[0])
    assert twice == once and count == 0
    back, count = m.rewrite(once, pairs[1])
    assert count == 3
    assert back == reverted(original)


def test_every_path_a_revert_writes_exists(tmp_path):
    # Engine 265e39b deleted gate/persona.py and gate/session_context.py:
    # a revert must never point a hook at them.
    home = tmp_path / "home"
    engine = home / "repo/agents/retinue"
    gate = home / "repo/agents/retinue-gate"
    guards = ("guard_external_writes", "guard_secrets", "record_approval")
    for folder, names in (
        (engine / "gate", guards),
        (engine / "hooks", m.ENGINE_HOOKS),
        (gate / "gate", guards),
    ):
        folder.mkdir(parents=True)
        for name in names:
            (folder / f"{name}.py").write_text("")
    applied, _ = m.rewrite(json.dumps(OLD), m.rules(engine, gate, home))
    back, _ = m.rewrite(applied, m.reverse_rules(engine, gate, home))
    paths = [
        Path(c.split('"')[1].replace("$HOME", str(home)))
        for c in commands(json.loads(back))
    ]
    assert len(paths) == 5
    missing = [p for p in paths if not p.exists()]
    assert not missing, missing


def test_other_paths_are_untouched(pairs):
    text = cmd("$HOME/repo/agents/retinue/bin/delegate.py") + cmd(
        "/opt/gate/guard_secrets.py"
    )
    assert m.rewrite(text, pairs[0]) == (text, 0)


def test_a_gate_outside_home_is_written_absolute():
    (_, gate_rule) = m.rules(ENGINE, Path("/opt/retinue-gate"), HOME)
    out = gate_rule[0].sub(
        gate_rule[1], "$HOME/repo/agents/retinue/gate/guard_secrets.py"
    )
    assert out == "/opt/retinue-gate/gate/guard_secrets.py"


def test_migrate_finds_settings_and_keeps_formatting_and_mode(tmp_path, pairs):
    repo = tmp_path / "org" / "repo" / ".claude"
    repo.mkdir(parents=True)
    local = repo / "settings.local.json"
    local.write_text(json.dumps(OLD, indent=4) + "\n")
    local.chmod(0o600)
    skipped = tmp_path / "org" / "node_modules" / "x" / ".claude"
    skipped.mkdir(parents=True)
    (skipped / "settings.json").write_text(json.dumps(OLD))
    (repo / "other.json").write_text(json.dumps(OLD))
    lines = []
    assert m.migrate([tmp_path], pairs[0], dry_run=True, out=lines.append) == 1
    assert "retinue/gate/" in local.read_text()
    assert m.migrate([tmp_path], pairs[0], out=lines.append) == 1
    text = local.read_text()
    assert (
        "retinue/gate/" not in text and text.endswith("}\n") and '    "hooks"' in text
    )
    assert local.stat().st_mode & 0o777 == 0o600
    assert "retinue/gate/" in (skipped / "settings.json").read_text()
    assert m.migrate([local], pairs[1], out=lines.append) == 1
    assert local.read_text() == reverted(json.dumps(OLD, indent=4) + "\n")
