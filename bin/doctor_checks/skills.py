from pathlib import Path

from .core import AMBER, GREEN, Context, Result, agents


def check_skills(ctx: Context) -> list:
    from link_skills import link_problems

    # Compare with the folder the lookup chose (instance, the agent's own
    # repo or engine). A link no listed skill wants (a skill dropped) or a
    # broken one is reported; linking removes only those into a source it
    # knows, so a broken one is the operator's to remove.
    results = []
    roots = ctx.loaded.skill_roots() if ctx.loaded else []
    for agent_id, agent in agents(ctx).items():
        names = agent.get("skills", [])
        if agent.get("home"):
            home = Path(agent["home"]).expanduser()
            results += stale_links(agent_id, home, names, roots)
        if not names:
            continue
        sources = ctx.loaded.agent_skill_sources(agent_id)
        wanted = {name: sources[name].folder for name in names}
        problems = link_problems(Path(agent["home"]).expanduser(), wanted)
        if not problems:
            results.append(
                Result("skills", GREEN, f"linked: {', '.join(names)}", agent=agent_id)
            )
            continue
        real = any(p.endswith("real folder") for p in problems)
        results.append(Result(
            "skills", AMBER, "; ".join(problems),
            fix=(f"move the folder aside, then python3 bin/link_skills.py --agent {agent_id}"
                 if real else f"python3 bin/link_skills.py --agent {agent_id}"),
            fix_safe=not real, agent=agent_id,
        ))  # fmt: skip
    return results or [Result("skills", GREEN, "no skills listed")]


def stale_links(agent_id: str, home: Path, names: list, roots: list) -> list:
    """An AMBER per skill link in `home` that no listed skill wants.

    Only links retinue could own: broken ones, or into a known source
    (`roots`, the agent's own `skills/`). A link into another folder is the
    repo's own (an org's onboarding links its shared skills), never reported.
    """
    folder = home / ".claude/skills"
    if not folder.is_dir():
        return []
    known = {Path(root).resolve() for root in [*roots, home / "skills"]}
    results = []
    for entry in sorted(folder.iterdir()):
        if entry.name in names or not entry.is_symlink():
            continue
        target = (folder / entry.readlink()).resolve()
        if target.exists() and target.parent not in known:
            continue
        results.append(Result(
            "skills", AMBER,
            f"{entry.name}: links to {entry.readlink()}, which no listed skill wants",
            fix=f"python3 bin/link_skills.py --agent {agent_id}; if it stays, rm {entry}",
            fix_safe=False, agent=agent_id,
        ))  # fmt: skip
    return results
