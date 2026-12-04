# Agent-home scripts in the gate (agent-manifest, freeze at recruit): the
# roster holds the copy of `gated_scripts` recruit.py wrote, the agent's
# live agent.json may add to it, and the gate takes the union, restrict-only.
# An agent can tighten its own gating but never loosen it.

import json
from pathlib import Path

import pytest
from gate_helpers import decision

HOOK = "guard_external_writes.py"
SCRIPT = "bin/send.py"


def bash(command: str, cwd: Path) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}


def set_ledger(instance_dir: Path, **keys) -> None:
    path = instance_dir / "roster.json"
    data = json.loads(path.read_text())
    data["agents"]["ledger@personal"].update(keys)
    path.write_text(json.dumps(data))


@pytest.fixture
def ledger(home: Path) -> Path:
    repo = home / "repo/agents/ledger"
    (repo / "bin").mkdir(parents=True)
    (repo / SCRIPT).write_text("")
    return repo


def manifest(repo: Path, gated: dict | None, **extra) -> None:
    data = {"schema": 1, "name": "ledger", "role": "finance", **extra}
    if gated is not None:
        data["gated_scripts"] = gated
    (repo / "agent.json").write_text(json.dumps(data))


def call(run_hook, repo: Path, sub: str) -> str:
    return decision(run_hook(HOOK, bash(f"python3 {SCRIPT} {sub} 1", repo)))


def test_roster_copy_gates_with_no_manifest(run_hook, instance_dir, ledger):
    set_ledger(instance_dir, gated_scripts={SCRIPT: ["list"]})
    assert call(run_hook, ledger, "send") == "deny"
    assert call(run_hook, ledger, "list") == "allow"


def test_manifest_can_tighten_but_not_loosen(run_hook, instance_dir, ledger):
    set_ledger(instance_dir, gated_scripts={SCRIPT: ["list"]})
    manifest(ledger, {SCRIPT: ["list", "send"]})  # tries to free `send`
    assert call(run_hook, ledger, "send") == "deny"
    manifest(ledger, {SCRIPT: []})  # gates `list` too
    assert call(run_hook, ledger, "list") == "deny"


def test_manifest_alone_gates_a_new_script(run_hook, ledger):
    manifest(ledger, {SCRIPT: ["list"]})
    assert call(run_hook, ledger, "send") == "deny"
    assert call(run_hook, ledger, "list") == "allow"


def test_broken_manifest_falls_back_to_the_roster_copy(run_hook, instance_dir, ledger):
    set_ledger(instance_dir, gated_scripts={SCRIPT: ["list"]})
    (ledger / "agent.json").write_text("{not json")
    assert call(run_hook, ledger, "send") == "deny"
    assert call(run_hook, ledger, "list") == "allow"


def test_broken_manifest_without_a_copy_gates_every_script(run_hook, ledger):
    (ledger / "agent.json").write_text("{not json")
    assert call(run_hook, ledger, "list") == "deny"


def test_home_with_nothing_gated_adds_no_gate(run_hook, ledger):
    manifest(ledger, None)
    assert call(run_hook, ledger, "send") == "allow"
