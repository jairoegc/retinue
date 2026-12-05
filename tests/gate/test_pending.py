import json
import os
import time
from pathlib import Path

import pytest
from gate_helpers import decision, reason

HOOK = "guard_external_writes.py"
APPROVE = "record_approval.py"
SECRETS = "guard_secrets.py"

MAIL = {
    "tool_name": "mcp__claude_ai_Gmail__send_message",
    "tool_input": {"to": "ana@example.org", "subject": "Quote", "body": "secret plan"},
}


def pending_dir(home: Path) -> Path:
    return home / ".local/state/retinue/pending"


def draft(result: dict) -> str:
    return reason(result).split("draft id ")[1][:12]


def test_deny_records_the_call_by_shape(run_hook, home):
    event = {**MAIL, "cwd": str(home / "repo/agents/steward")}
    approval_id = draft(run_hook(HOOK, event))
    record = json.loads((pending_dir(home) / f"{approval_id}.json").read_text())
    assert record["tool"] == MAIL["tool_name"]
    assert record["target"] == "mail"
    assert record["cwd"] == str(home / "repo/agents/steward")
    assert abs(record["at"] - time.time()) < 60


def test_record_holds_no_tool_input(run_hook, home):
    approval_id = draft(run_hook(HOOK, MAIL))
    text = (pending_dir(home) / f"{approval_id}.json").read_text()
    for word in ("ana@example.org", "Quote", "secret plan"):
        assert word not in text


@pytest.mark.parametrize(
    "event, target",
    [
        ({"tool_name": "Bash",
          "tool_input": {"command": "git push origin x"}}, "git push"),
        ({"tool_name": "Bash", "tool_input": {"command": "gh pr create --fill"}}, "pr"),
        ({"tool_name": "mcp__claude_ai_Atlassian_Rovo__createJiraIssue",
          "tool_input": {"summary": "x"}}, "jira"),
        ({"tool_name": "mcp__claude_ai_Atlassian_Rovo__updateConfluencePage",
          "tool_input": {"body": "x"}}, "confluence"),
        ({"tool_name": "mcp__claude_ai_Microsoft_365__teams_send_chat_message",
          "tool_input": {"text": "x"}}, "chat"),
        ({"tool_name": "Bash",
          "tool_input": {"command": "gh issue create --title x --body y"}}, "github"),
        ({"tool_name": "Bash",
          "tool_input": {"command": "gh api repos/o/r/issues -f title=x"}}, "github"),
        ({"tool_name": "Bash",
          "tool_input": {"command": "curl -X POST https://example.org/hook -d x=1"}},
         "web request"),
        ({"tool_name": "Bash",
          "tool_input": {"command": "wget --post-data=x=1 https://example.org/hook"}},
         "web request"),
    ],
)  # fmt: skip
def test_target_kind_comes_from_the_tool(run_hook, home, event, target):
    approval_id = draft(run_hook(HOOK, event))
    record = json.loads((pending_dir(home) / f"{approval_id}.json").read_text())
    assert record["target"] == target


def test_approving_clears_the_pending_record(run_hook, home):
    approval_id = draft(run_hook(HOOK, MAIL))
    run_hook(APPROVE, {"prompt": f"approve {approval_id}"})
    assert not (pending_dir(home) / f"{approval_id}.json").exists()


def test_expired_records_are_swept_on_the_next_deny(run_hook, home):
    old = pending_dir(home) / "0123456789ab.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"at": time.time() - 3600}))
    os.utime(old, (time.time() - 3600, time.time() - 3600))
    run_hook(HOOK, MAIL)
    assert not old.exists()


def test_unwritable_pending_folder_keeps_the_deny(run_hook, home):
    # A file where the folder should be: the record can't be written.
    blocker = pending_dir(home)
    blocker.parent.mkdir(parents=True)
    blocker.write_text("not a folder")
    result = run_hook(HOOK, MAIL)
    assert decision(result) == "deny"
    assert "draft id" in reason(result)


def test_shell_cannot_touch_the_pending_folder(run_hook):
    event = {
        "tool_name": "Bash",
        "tool_input": {
            "command": "echo '{}' > ~/.local/state/retinue/pending/0123456789ab.json"
        },
    }
    result = run_hook(SECRETS, event)
    assert decision(result) == "deny"
    assert "pending" in reason(result)


def test_a_shell_write_of_no_known_kind_is_other():
    import sys

    from gate_helpers import HOOKS_DIR

    sys.path.insert(0, str(HOOKS_DIR))
    from guard_external_writes import target_kind

    assert target_kind("Bash", "echo hi") == "other"
    assert target_kind("Bash", "cd /r && git push origin dev") == "git push"
    assert target_kind("Bash", "curl -s https://example.org && gh pr create") == "pr"
