# ----------------------------------------------------------------------------
#  FILE     link_skills.py
#  PURPOSE  Link skills (instance, agent repo, engine) into the agent repos listing them.
#  PART OF  retinue
#  CREATED  2026-10-21
# ----------------------------------------------------------------------------
#  WHY      Skills must sit in an agent's .claude/skills/ to load; roles
#           can be @imported, skills can't. A symlink keeps one copy, where
#           the lookup found it (verified 2026-10-21: Claude Code follows it
#           in -p runs).
#  READ     Local only: the link is listed in the agent repo's
#           .git/info/exclude, so no tracked file changes. Safe to re-run.
#           Which folder a name links to is instance.skill_sources()'s
#           answer per agent (agent_skill_sources): instance, then the
#           agent's own skills/, then engine. An agent's own skill is
#           linked too, to its folder inside the repo.
#  GOTCHA   A real folder with the same name is the agent's own skill: never
#           replaced. A link into a folder no source knows (another repo's
#           skills, a retired pack's folder) is left alone; the doctor's
#           skills area reports it.
# ----------------------------------------------------------------------------
"""Link each roster agent's skills into its repo.

Usage:
    python3 bin/link_skills.py [--agent ID]
"""

import logging
import sys
from pathlib import Path

import instance

logger = logging.getLogger("link_skills")


class LinkError(Exception):
    """A link can't be made without destroying something."""


def link_problems(home: Path, wanted: dict) -> list:
    """What is wrong with `home`'s links, against {name: folder it should be}."""
    problems = []
    for name, folder in wanted.items():
        target = home / ".claude/skills" / name
        if not target.is_symlink():
            problems.append(
                f"{name}: {'real folder' if target.exists() else 'missing'}"
            )
        elif not target.exists():
            problems.append(f"{name}: broken")
        elif target.readlink() != Path(folder).expanduser().absolute():
            # By the link's own text: one to a version folder instead of
            # `current` resolves the same today and goes stale on adoption.
            problems.append(f"{name}: points elsewhere")
    return problems


def exclude(home: Path, name: str) -> None:
    info = home / ".git/info"
    if not info.is_dir():  # a worktree or no git: nothing to exclude from
        return
    line = f"/.claude/skills/{name}"
    path = info / "exclude"
    lines = path.read_text().splitlines() if path.exists() else []
    if line not in lines:
        path.write_text("\n".join(lines + [line]) + "\n")


def link_agent(home: Path, wanted: dict, roots: list) -> list:
    """Make `home`'s skill links match `wanted`. Returns what changed.

    Args:
        home: the agent repo.
        wanted: {skill name: the folder the lookup chose}.
        roots: every source's `skills/` folder; a link into one of them that
            `wanted` doesn't name is stale and removed.

    Raises:
        LinkError: a real folder stands where a link should go.
    """
    skills = home / ".claude/skills"
    skills.mkdir(parents=True, exist_ok=True)
    known = {Path(root).resolve() for root in roots}
    actions = []
    for name, folder in wanted.items():
        target = skills / name
        # Unresolved (D7): a link to <opt>/engine/current/skills/x follows
        # each adoption; a resolved one would pin today's version.
        chosen = Path(folder).expanduser().absolute()
        if target.exists() and not target.is_symlink():
            raise LinkError(
                f"{target} is a real folder; move it before linking {name}."
            )
        if target.is_symlink() and target.exists() and target.readlink() == chosen:
            exclude(home, name)
            continue
        target.unlink(missing_ok=True)
        target.symlink_to(chosen)
        exclude(home, name)
        actions.append(f"linked {name}")
    for entry in sorted(skills.iterdir()):
        if entry.name in wanted or not entry.is_symlink():
            continue
        # Only links into a known source are ours to remove.
        if (skills / entry.readlink()).resolve().parent in known:
            entry.unlink()
            actions.append(f"removed {entry.name}")
    return actions


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    loaded = instance.current_or_exit()
    only = argv[1] if len(argv) == 2 and argv[0] == "--agent" else None
    if argv and only is None:
        logger.error("%s", __doc__)
        return 2
    failed = False
    roots = loaded.skill_roots()
    for agent_id, agent in loaded.roster["agents"].items():
        if only and agent_id != only:
            continue
        names = agent.get("skills", [])
        home = Path(agent["home"]).expanduser()
        if not names and not (home / ".claude/skills").is_dir():
            continue
        try:
            sources = loaded.agent_skill_sources(agent_id)
            wanted = {name: sources[name].folder for name in names}
            own_root = [home / "skills"] if (home / "skills").is_dir() else []
            for action in link_agent(home, wanted, roots + own_root):
                logger.info("%s: %s", agent_id, action)
        except LinkError as exc:
            logger.error("%s: %s", agent_id, exc)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
