import re

import pytest
from gate_helpers import decision, reason

HOOK = "guard_external_writes.py"
APPROVE = "record_approval.py"


def bash(command: str, description: str = "run it") -> dict:
    return {
        "tool_name": "Bash",
        "tool_input": {"command": command, "description": description},
    }


def draft(result: dict) -> str:
    return re.search(r"draft id ([0-9a-f]{12})", reason(result)).group(1)


@pytest.mark.parametrize(
    "command",
    [
        "git push origin feat-ABC-1-x",
        "git -C ../repo push",
        "git -c core.x=y push --force-with-lease",
        "git add . && git commit -m wip && git push",
        "gh issue close 7",
        # Every gh family writes unless its verb says otherwise (2.7).
        "gh repo create o/r --private --source /tmp/x --remote origin",
        "gh repo edit o/r --description x",
        "gh repo delete o/r --yes",
        "gh repo rename other",
        "gh repo archive o/r",
        "gh repo fork o/r --clone",
        "gh repo sync",
        "gh release create v1 --notes x",
        "gh release delete v1 --yes",
        "gh release upload v1 dist/x.zip",
        "gh gist create notes.md",
        "gh gist delete 1234",
        "gh secret set TOKEN --body x",
        "gh secret delete TOKEN",
        "gh variable set MODE --body x",
        "gh label create bug",
        "gh workflow run deploy.yml",
        "gh workflow disable deploy.yml",
        "gh run cancel 12",
        "gh run rerun 12",
        "gh run delete 12",
        "gh auth login",
        "gh api -X POST repos/o/r/issues",
        "gh api --method=PATCH repos/o/r",
        "gh api repos/o/r/issues -f title=x",
    ],
)
def test_shell_external_writes_need_approval(run_hook, command):
    result = run_hook(HOOK, bash(command))
    assert decision(result) == "deny"
    assert "draft id" in reason(result)


@pytest.mark.parametrize(
    "command",
    ["gh pr create --fill", "gh pr merge 12 --squash", "gh pr comment 12 --body hi"],
)
def test_pull_requests_pass_without_a_card(run_hook, command):
    """A kind the operator stopped asking about (EST-31)."""
    assert decision(run_hook(HOOK, bash(command))) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "git log --oneline -5",
        "git fetch origin",
        "git status",
        "git commit -m 'push the button'",
        "gh pr view 12",
        "gh pr list",
        "gh issue list",
        "gh pr checks 12",
        "gh pr diff 12",
        "gh repo view o/r",
        "gh repo list",
        "gh release view v1",
        "gh release list",
        "gh run view 12",
        "gh run list",
        "gh secret list",
        "gh variable list",
        "gh label list",
        "gh workflow list",
        "gh gist list",
        "gh auth status",
        "gh status",
        "gh search repos owner",
        "gh browse",
        "gh --version",
        "gh -R o/r pr view 1",
        "gh api repos/o/r/pulls",
        "echo git push",
        "ls",
    ],
)
def test_reading_and_local_work_pass(run_hook, command):
    assert decision(run_hook(HOOK, bash(command))) == "allow"


@pytest.mark.parametrize("command", ["gh", "gh repo", "gh pr", "gh help"])
def test_gh_alone_or_a_bare_noun_prints_help(run_hook, command):
    assert decision(run_hook(HOOK, bash(command))) == "allow"


def test_approval_binds_to_the_command_not_the_description(run_hook):
    first = run_hook(HOOK, bash("git push origin feat-x", "push the branch"))
    approval_id = draft(first)
    run_hook(APPROVE, {"prompt": f"approve {approval_id}"})
    retried = bash("git push origin feat-x", "push feature branch to origin")
    assert decision(run_hook(HOOK, retried)) == "allow"
    assert decision(run_hook(HOOK, retried)) == "deny"


def test_approval_does_not_cover_another_command(run_hook):
    approval_id = draft(run_hook(HOOK, bash("git push origin feat-x")))
    run_hook(APPROVE, {"prompt": f"approve {approval_id}"})
    assert decision(run_hook(HOOK, bash("git push origin prod"))) == "deny"


def test_delegated_run_never_pushes(run_hook):
    result = run_hook(HOOK, bash("git push"), delegated=True)
    assert decision(result) == "deny"
    assert "delegated runs never write externally" in reason(result)
