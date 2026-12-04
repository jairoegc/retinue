# The gate's policy file (gate-standalone 2.1-2.3, 3.1): strict keys, stale
# sources fail closed, a missing policy denies what it would vouch for, and
# the file itself is out of every session's reach.

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from gate_helpers import HOOKS_DIR, decision, reason

sys.path.insert(0, str(HOOKS_DIR))
import policy

GENERATOR = HOOKS_DIR.parent / "bin" / "gate_policy.py"
SEND = {
    "tool_name": "mcp__claude_ai_Gmail__send_message",
    "tool_input": {"to": "someone@example.org", "body": "hello"},
}


def policy_file(home: Path) -> Path:
    return home / ".config/retinue-gate/gate.json"


def generator(home: Path, command: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run(
        [sys.executable, str(GENERATOR), command],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


# --[ loader ]----------------------------------------------------------------


def test_an_unknown_key_is_refused_by_name():
    with pytest.raises(policy.PolicyError, match="unknown key 'surprise'"):
        policy.validate({"version": 1, "surprise": True})


def test_an_unknown_agent_key_is_refused():
    data = {"version": 1, "agents": {"a@x": {"folder": "/a", "home": "/a"}}}
    with pytest.raises(policy.PolicyError, match="unknown key 'home'"):
        policy.validate(data)


def test_another_version_is_refused():
    with pytest.raises(policy.PolicyError, match="version 2"):
        policy.validate({"version": 2})


def test_the_env_var_moves_the_policy(tmp_path, monkeypatch):
    monkeypatch.setenv(policy.POLICY_ENV, str(tmp_path / "p.json"))
    assert policy.policy_path() == tmp_path / "p.json"
    assert policy.load() is None


# --[ generator ]-------------------------------------------------------------


def test_the_written_policy_is_current_and_private(home):
    assert generator(home, "check").returncode == 0
    assert policy_file(home).stat().st_mode & 0o777 == 0o600
    data = json.loads(policy_file(home).read_text())
    assert data["generated_by"] == "retinue"
    assert "grant.py" in " ".join(data["scripts"])


def test_a_roster_edit_makes_the_policy_stale(home, instance_dir):
    roster = instance_dir / "roster.json"
    roster.write_text(roster.read_text() + "\n")
    done = generator(home, "check")
    assert done.returncode == 1 and "stale" in done.stdout


# --[ guards ]----------------------------------------------------------------


def test_a_stale_policy_denies_external_writes_naming_the_fix(
    run_raw, home, instance_dir
):
    roster = instance_dir / "roster.json"
    roster.write_text(roster.read_text() + "\n")
    result = run_raw("guard_external_writes.py", SEND)
    assert decision(result) == "deny"
    assert "changed after the policy was written" in reason(result)
    assert "gate_policy.py write" in reason(result)


def test_a_corrupt_policy_denies_external_writes(run_raw, home):
    policy_file(home).write_text("{")
    result = run_raw("guard_external_writes.py", SEND)
    assert decision(result) == "deny"
    assert "blocking to be safe" in reason(result)


def test_a_corrupt_policy_never_blocks_the_secrets_guard_by_itself(run_raw, home):
    policy_file(home).write_text("{")
    event = {"tool_name": "Read", "tool_input": {"file_path": "/srv/app/README.md"}}
    assert run_raw("guard_secrets.py", event) is None


def test_a_corrupt_policy_gates_every_script_call(run_raw, home):
    policy_file(home).write_text("{")
    event = {"tool_name": "Bash", "tool_input": {"command": "python3 tool.py list"}}
    assert decision(run_raw("guard_external_writes.py", event)) == "deny"


def test_without_a_policy_no_approval_is_recorded(run_raw, home):
    policy_file(home).unlink()
    run_raw("record_approval.py", {"prompt": "approve 0123456789ab"})
    assert not (home / ".local/state/retinue" / "approvals").exists()


def test_without_a_policy_writes_are_fenced_to_the_session_folder(run_raw, home):
    policy_file(home).unlink()
    repo = home / "repo/acme/app"
    repo.mkdir(parents=True)
    outside = {"tool_name": "Write", "tool_input": {"file_path": str(home / "x.md")}}
    inside = {"tool_name": "Write", "tool_input": {"file_path": str(repo / "x.md")}}
    assert (
        decision(run_raw("guard_write_grants.py", outside, project_dir=str(repo)))
        == "deny"
    )
    assert run_raw("guard_write_grants.py", inside, project_dir=str(repo)) is None


@pytest.mark.parametrize("tool", ["Read", "Write", "Edit"])
def test_the_policy_file_is_out_of_reach(run_raw, home, tool):
    event = {"tool_name": tool, "tool_input": {"file_path": str(policy_file(home))}}
    result = run_raw("guard_secrets.py", event)
    assert decision(result) == "deny"
    assert "policy" in reason(result)


def test_the_policy_file_is_out_of_reach_from_the_shell(run_raw, home):
    event = {
        "tool_name": "Bash",
        "tool_input": {"command": "cat ~/.config/retinue-gate/gate.json"},
    }
    assert decision(run_raw("guard_secrets.py", event)) == "deny"


GUARDS = (
    "guard_secrets", "guard_external_writes", "guard_write_grants",
    "guard_state_owners", "record_approval", "approval_cards",
    "gate_cli", "common", "policy", "twg",
)  # fmt: skip


@pytest.mark.parametrize("module", GUARDS)
def test_a_guard_imports_no_retinue_code(module):
    # Only gate/ on the path: a guard that reached for bin/ fails to import.
    code = (
        "import sys; sys.path[:] = [p for p in sys.path if not p.endswith('/bin')];"
        f"sys.path.insert(0, {str(HOOKS_DIR)!r});"
        f"import {module}; "
        "bad = {'instance', 'packs', 'product', 'grants', 'addressing'} & set(sys.modules);"
        "sys.exit(sorted(bad) or 0)"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code],
        cwd=HOOKS_DIR,
        env={"HOME": os.environ["HOME"]},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def test_with_an_override_both_policy_files_are_out_of_reach(
    run_raw, home, monkeypatch
):
    monkeypatch.setenv(policy.POLICY_ENV, str(home / "elsewhere/mine.json"))
    for path in ("~/.config/retinue-gate/gate.json", str(home / "elsewhere/mine.json")):
        event = {"tool_name": "Read", "tool_input": {"file_path": path}}
        assert decision(run_raw("guard_secrets.py", event)) == "deny", path
