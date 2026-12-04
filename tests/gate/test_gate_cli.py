# gate_cli.py (gate-standalone 2.4): the operator approves from a terminal;
# no tool call may run it, and no harness shell may approve.

import sys

import pytest
from gate_helpers import HOOKS_DIR, decision

sys.path.insert(0, str(HOOKS_DIR))
import gate_cli
import record_approval

DRAFT = "0123456789ab"


@pytest.fixture
def state(home, monkeypatch, sync_policy):
    sync_policy()
    approvals = home / ".local/state/retinue" / "approvals"
    pending = home / ".local/state/retinue" / "pending"
    for module in (gate_cli, record_approval):
        monkeypatch.setattr(module, "APPROVALS_DIR", approvals)
        monkeypatch.setattr(module, "PENDING_DIR", pending)
    return approvals, pending


def run(approval_id, typed, environ=None, interactive=True):
    lines = []
    code = gate_cli.approve(
        approval_id,
        ask=lambda prompt: typed,
        out=lines.append,
        environ=environ or {},
        interactive=interactive,
    )
    return code, "\n".join(lines)


def test_a_typed_confirmation_at_a_terminal_approves(state):
    approvals, pending = state
    pending.mkdir(parents=True)
    (pending / f"{DRAFT}.json").write_text(
        '{"tool": "Bash", "target": "shell", "cwd": "/r", "at": 0}'
    )
    code, text = run(DRAFT, DRAFT)
    assert code == 0 and (approvals / DRAFT).exists()
    assert "Bash on shell in /r" in text
    assert not (pending / f"{DRAFT}.json").exists()


def test_a_wrong_confirmation_approves_nothing(state):
    approvals, _ = state
    assert run(DRAFT, "y")[0] == 1
    assert not approvals.exists()


@pytest.mark.parametrize("marker", ["OPENCODE", "CLAUDECODE", "OPENCODE_SESSION_ID"])
def test_a_harness_shell_cannot_approve(state, marker):
    approvals, _ = state
    code, text = run(DRAFT, DRAFT, environ={marker: "1"})
    assert code == 1 and marker in text and not approvals.exists()


def test_without_a_terminal_nothing_is_approved(state):
    approvals, _ = state
    code, text = run(DRAFT, DRAFT, interactive=False)
    assert code == 1 and "not a terminal" in text and not approvals.exists()


def test_a_delegated_run_cannot_approve(state, monkeypatch):
    approvals, _ = state
    monkeypatch.setenv("RETINUE_DELEGATED", "1")
    code, text = run(DRAFT, DRAFT)
    assert code == 1 and "delegated" in text and not approvals.exists()


def test_without_a_policy_nothing_is_approved(state, home):
    (home / ".config/retinue-gate" / "gate.json").unlink()
    approvals, _ = state
    code, text = run(DRAFT, DRAFT)
    assert code == 1 and "no gate policy" in text and not approvals.exists()


def test_a_bad_id_is_refused(state):
    assert run("nothex", "nothex")[0] == 2


@pytest.mark.parametrize(
    "command",
    [
        f"python3 gate/gate_cli.py approve {DRAFT}",
        f"cd gate && python3 'gate_cli.py' 'approve' {DRAFT}",
        f"env -i python3 ~/x/gate_cli.py APPROVE {DRAFT}",
        "python3 -c 'import record_approval; record_approval.record_approvals(\"x\")'",
        "python3 -c 'from gate_cli import approve; approve(\"x\")'",
    ],
)
def test_no_tool_call_runs_the_approve_command(run_hook, command):
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    assert decision(run_hook("guard_secrets.py", event)) == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "python3 gate/gate_cli.py status",
        "git add gate/gate_cli.py gate/record_approval.py",
        "python3 -m pytest tests/gate/test_gate_cli.py -k approve",
    ],
)
def test_naming_the_files_is_not_running_approve(run_hook, command):
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    assert run_hook("guard_secrets.py", event) is None
