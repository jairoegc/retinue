# ----------------------------------------------------------------------------
#  FILE     agent_match.py
#  PURPOSE  Resolve a folder or a session title to the roster agent it
#           belongs to.
#  PART OF  retinue
#  CREATED  2026-11-18
# ----------------------------------------------------------------------------
#  WHY      `oc_service.py` renames sessions by the home rule. The pulse kept
#           its own copy and left for the pets repo (pets-standalone);
#           this is the engine's.
#  READ     Imports nothing heavy, so a caller pays for these few functions
#           only.
#  GOTCHA   Two rules on purpose: `agent_for` (delegations, drafts)
#           takes sibling dev-task worktrees and compares paths as
#           given; `agent_from_folder` (OpenCode) resolves symlinks and knows
#           no worktree prefix. Unifying them changes who owns a pet.
# ----------------------------------------------------------------------------
"""Which roster agent a folder or a title belongs to."""

from pathlib import Path


def in_sibling_worktree(cwd: Path, home: Path) -> bool:
    # devtask.py puts a task's worktree beside the repo: <parent>/.wt-<repo>-<branch>.
    if home.parent not in cwd.parents:
        return False
    return cwd.relative_to(home.parent).parts[0].startswith(f".wt-{home.name}-")


def agent_for(cwd: Path, agents: dict) -> str | None:
    # Longest home wins, as in the persona hook; a worktree under
    # <repo>/.claude/worktrees/ resolves to its repo by the same rule. For
    # sibling worktrees the longer repo name wins, so .wt-app-two-x is
    # app-two's, not app's.
    best, rank = None, (-1, -1)
    for agent_id, agent in agents.items():
        if not agent.get("home"):
            continue
        home = Path(agent["home"]).expanduser()
        inside = cwd == home or home in cwd.parents
        if (inside or in_sibling_worktree(cwd, home)) and (
            (len(home.parts), len(home.name)) > rank
        ):
            best, rank = agent_id, (len(home.parts), len(home.name))
    return best


def agent_from_title(title: str, agents: dict) -> str | None:
    """The roster agent a session title names, if any.

    Summons title a session `<persona>@<org>: <title>`, so a summoned agent
    keeps its colour and glyph instead of the neutral worker look.
    """
    prefix = (title or "").split(":")[0].strip()
    name, _, org = prefix.partition("@")
    if not name:
        return None
    if prefix in agents:  # an agent with no persona is titled by its id
        return prefix
    for agent_id, agent in agents.items():
        if agent.get("persona") == name and agent_id.rpartition("@")[2] == org:
            return agent_id
    return None


def agent_from_folder(folder: Path, agents: dict) -> str | None:
    """The roster agent whose home holds `folder`, the deepest home first.

    A session the operator opened by hand has no summon title, but its
    folder still says whose it is.
    """
    try:
        folder = Path(folder).expanduser().resolve()
    except OSError:
        return None
    best, depth = None, -1
    for agent_id, agent in agents.items():
        home = agent.get("home")
        if not home:
            continue
        home = Path(home).expanduser().resolve()
        if (folder == home or home in folder.parents) and len(home.parts) > depth:
            best, depth = agent_id, len(home.parts)
    return best
