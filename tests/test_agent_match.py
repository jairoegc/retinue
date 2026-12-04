"""Roster resolution: which agent a folder or a session title belongs to."""

from pathlib import Path

from agent_match import (
    agent_for,
    agent_from_folder,
    agent_from_title,
    in_sibling_worktree,
)

ACME = {
    "app@acme": {"home": "/repo/acme/app"},
    "app-two@acme": {"home": "/repo/acme/app-two"},
    "plan@acme": {"home": "/repo/acme/planning", "persona": "Plan"},
}


# --[ agent_for: delegations, with sibling worktrees ]-------------------------


def test_a_sibling_dev_task_worktree_resolves_to_its_repo():
    # devtask.py puts a task's worktree beside the repo as .wt-<repo>-<branch>.
    assert agent_for(Path("/repo/acme/.wt-app-fix-thing"), ACME) == "app@acme"


def test_a_sibling_worktree_of_a_longer_named_repo_goes_to_that_repo():
    # .wt-app-two-x is app-two's, not app's: the longer name wins.
    assert agent_for(Path("/repo/acme/.wt-app-two-fix-x"), ACME) == "app-two@acme"


def test_a_folder_beside_the_repo_without_the_prefix_is_no_agent():
    assert agent_for(Path("/repo/acme/app-notes"), ACME) is None


def test_the_sibling_rule_is_a_prefix_match():
    # A worktree belongs to a repo when its name starts `.wt-<repo>-`; the
    # longer-name tie-break is agent_for's rank, not this predicate.
    assert in_sibling_worktree(Path("/repo/acme/.wt-app-fix"), Path("/repo/acme/app"))
    assert in_sibling_worktree(
        Path("/repo/acme/.wt-app-two-fix"), Path("/repo/acme/app-two")
    )
    assert not in_sibling_worktree(Path("/repo/acme/app-notes"), Path("/repo/acme/app"))


# --[ agent_from_folder: OpenCode, no worktree prefix rule ]-------------------


def test_a_session_in_a_subfolder_or_a_claude_worktree_resolves_to_its_agent():
    assert agent_from_folder(Path("/repo/acme/app/src"), ACME) == "app@acme"
    assert (
        agent_from_folder(Path("/repo/acme/app/.claude/worktrees/feat-x"), ACME)
        == "app@acme"
    )


def test_a_folder_beside_the_repo_is_not_its_agent():
    assert agent_from_folder(Path("/repo/acme/app-notes"), ACME) is None


def test_agent_from_folder_prefers_the_deepest_home():
    agents = {
        "org@acme": {"home": "/repo/acme"},
        "plan@acme": {"home": "/repo/acme/planning"},
    }
    assert agent_from_folder(Path("/repo/acme/planning/x"), agents) == "plan@acme"
    assert agent_from_folder(Path("/repo/acme/other"), agents) == "org@acme"
    assert agent_from_folder(Path("/elsewhere"), agents) is None


# --[ agent_from_title: a summoned session names its agent ]-------------------


def test_agent_from_title_matches_persona_and_org():
    assert agent_from_title("plan@acme: x", ACME) == "plan@acme"
    assert agent_from_title("Plan@acme: x", ACME) == "plan@acme"
    assert agent_from_title("Plan@other: x", ACME) is None
    assert agent_from_title("", ACME) is None
