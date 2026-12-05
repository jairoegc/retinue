import json
import os
import subprocess
import sys
from pathlib import Path

from gate_helpers import HOOKS_DIR

SCRIPT = HOOKS_DIR / "approval_cards.py"


def status(home: Path) -> dict:
    env = {**os.environ, "HOME": str(home)}
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "status"],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return json.loads(done.stdout)


def switch(instance_dir: Path, value) -> None:
    path = instance_dir / "instance.json"
    data = json.loads(path.read_text())
    data["services"]["gate"]["approval_cards"] = value
    path.write_text(json.dumps(data))


def test_cards_are_off_by_default(home):
    result = status(home)
    assert result["on"] is False and result["switch"] is False
    assert result["fence"] is True and result["ttl_seconds"] == 600
    assert result["log"] == str(home / ".local/state/retinue/approval-cards.jsonl")


def test_only_a_literal_true_turns_them_on(home, instance_dir, sync_policy):
    # The switch reaches the gate through the policy the engine writes.
    switch(instance_dir, "yes")
    sync_policy()
    assert status(home)["on"] is False
    switch(instance_dir, True)
    sync_policy()
    assert status(home)["on"] is True


def test_no_instance_keeps_them_off(home, instance_dir):
    (home / ".config/retinue/instance").unlink()
    assert status(home)["on"] is False


def test_the_ttl_is_the_approval_lifetime():
    sys.path.insert(0, str(HOOKS_DIR))
    import approval_cards
    from common import APPROVAL_TTL_SECONDS

    assert approval_cards.status()["ttl_seconds"] == APPROVAL_TTL_SECONDS


def test_status_names_the_pending_folder(home):
    # The plugin reads each draft's record from there when it raises a card;
    # it sits beside the card log in the gate's state folder.
    result = status(home)
    assert result["pending"] == str(Path(result["log"]).parent / "pending")
    assert result["pending"].startswith(str(home))


def test_a_fence_gap_keeps_them_off(monkeypatch):
    sys.path.insert(0, str(HOOKS_DIR))
    import approval_cards
    import guard_secrets
    from policy import Policy

    found = Policy({"version": 1, "refused_programs": {"t3": "T3 Code's CLI"}})
    monkeypatch.setattr(approval_cards, "policy_or_none", lambda: found)
    monkeypatch.setattr(approval_cards, "switch_on", lambda loaded: True)
    monkeypatch.setattr(guard_secrets, "find_secret", lambda event: None)
    result = approval_cards.status()
    assert result["on"] is False and result["fence"] is False
    assert "t3" in result["gaps"]


def test_outcomes_are_counted_since_a_time(tmp_path):
    sys.path.insert(0, str(HOOKS_DIR))
    import approval_cards

    log = tmp_path / "cards.jsonl"
    log.write_text(
        "\n".join(
            [
                json.dumps({"at": 100, "draft": "a" * 12, "outcome": "granted"}),
                json.dumps({"at": 200, "draft": "b" * 12, "outcome": "declined"}),
                json.dumps({"at": 300, "draft": "c" * 12, "outcome": "bogus"}),
                "{broken",
            ]
        )
    )
    counts = approval_cards.outcomes_since(150, log)
    assert counts["declined"] == 1 and counts["granted"] == 0
    assert approval_cards.outcomes_since(0, tmp_path / "missing")["granted"] == 0


def test_a_bad_argument_prints_usage():
    done = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2 and "Usage" in done.stderr


# --[ block messages name the channel that will answer ]---------------------


def _external_block(run_hook) -> str:
    event = {
        "tool_name": "mcp__claude_ai_Atlassian_Rovo__editJiraIssue",
        "tool_input": {"issueIdOrKey": "TCK-1", "fields": {"summary": "x"}},
    }
    from gate_helpers import decision, reason

    result = run_hook("guard_external_writes.py", event)
    assert decision(result) == "deny"
    return reason(result)


def test_external_block_is_card_first_when_cards_are_on(
    run_hook, instance_dir, sync_policy
):
    switch(instance_dir, True)
    sync_policy()
    text = _external_block(run_hook)
    assert "draft id" in text
    assert "on the approval card" in text
    assert "reply `approve" not in text
    assert "never ask for a typed code" in text


def test_external_block_keeps_the_typed_form_when_cards_are_off(run_hook):
    text = _external_block(run_hook)
    assert "reply `approve " in text
    assert "on the approval card" not in text


def test_a_delegated_run_still_returns_a_draft_with_cards_on(
    run_hook, instance_dir, sync_policy
):
    from gate_helpers import reason

    switch(instance_dir, True)
    sync_policy()
    event = {
        "tool_name": "mcp__claude_ai_Atlassian_Rovo__editJiraIssue",
        "tool_input": {"issueIdOrKey": "TCK-1", "fields": {"summary": "x"}},
    }
    text = reason(run_hook("guard_external_writes.py", event, delegated=True))
    assert "never write externally" in text
    assert "approval card" not in text
