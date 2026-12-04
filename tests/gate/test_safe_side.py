# What each hook does when the operator has no instance pointer at all
# (design D2), and when the pointer leads to a corrupt instance.

from gate_helpers import decision, reason

SEND = {"tool_name": "mcp__claude_ai_Gmail__send_message", "tool_input": {"to": "x"}}


def test_without_pointer_secrets_guard_still_blocks(run_hook, home):
    (home / ".config/retinue/instance").unlink()
    event = {"tool_name": "Read", "tool_input": {"file_path": "/srv/app/.env"}}
    result = run_hook("guard_secrets.py", event)
    assert decision(result) == "deny"
    assert reason(result).startswith("Gate: ")


def test_without_policy_external_write_is_denied_naming_the_policy(run_hook, home):
    # No pointer, so no policy either (the fixture drops it with the pointer).
    (home / ".config/retinue/instance").unlink()
    result = run_hook("guard_external_writes.py", SEND)
    assert decision(result) == "deny"
    assert "no gate policy at" in reason(result)
    assert ".config/retinue-gate/gate.json" in reason(result)


def test_without_pointer_no_approval_is_recorded(run_hook, home):
    (home / ".config/retinue/instance").unlink()
    assert run_hook("record_approval.py", {"prompt": "approve 0123456789ab"}) is None
    assert not (home / ".local/state/retinue/approvals").exists()


def test_without_pointer_state_writes_pass(run_hook, home, instance_dir):
    (home / ".config/retinue/instance").unlink()
    event = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(instance_dir / "shared-context/sessions.json")},
    }
    assert decision(run_hook("guard_state_owners.py", event)) == "allow"


def test_broken_pointer_counts_as_no_policy(run_hook, home, tmp_path):
    pointer = home / ".config/retinue/instance"
    pointer.unlink()
    pointer.symlink_to(tmp_path / "gone")
    result = run_hook("guard_external_writes.py", SEND)
    assert decision(result) == "deny"
    assert "no gate policy at" in reason(result)


def test_corrupt_instance_never_blocks_the_secrets_guard_by_itself(
    run_hook, instance_dir
):
    (instance_dir / "roster.json").write_text("{")
    event = {"tool_name": "Read", "tool_input": {"file_path": "/srv/app/README.md"}}
    assert decision(run_hook("guard_secrets.py", event)) == "allow"


def test_corrupt_instance_denies_external_writes(run_hook, instance_dir):
    (instance_dir / "roster.json").write_text("{")
    result = run_hook("guard_external_writes.py", SEND)
    assert decision(result) == "deny"
    assert "blocking to be safe" in reason(result)


def test_names_come_from_the_instance(run_hook):
    result = run_hook("guard_external_writes.py", SEND, delegated=True)
    assert reason(result) == (
        "Warden: delegated runs never write externally. Return this call to "
        "Chief as a draft (tool name and full input)."
    )
