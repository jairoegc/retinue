import time
from pathlib import Path

from .core import AMBER, GREEN, RED, Context, Result, agents

LEARNED_MAX_LINES = 40

LEARN_BRANCH_MAX_DAYS = 14


def retinue_homes(ctx: Context) -> dict:
    org = ctx.loaded.orchestrator["id"].partition("@")[2]
    return {
        agent_id: Path(agent["home"]).expanduser()
        for agent_id, agent in agents(ctx).items()
        if agent_id.partition("@")[2] == org
        and not ctx.loaded.role_flag(agent, "devtask")
    }


def stale_learn_branches(ctx: Context, home: Path) -> list:
    _, out = ctx.run([
        "git", "-C", str(home), "branch", "--list", "learn-*",
        "--format=%(refname:short) %(committerdate:unix)",
    ])  # fmt: skip
    stale = []
    for line in out.splitlines():
        name, _, stamp = line.partition(" ")
        if stamp.isdigit() and time.time() - int(stamp) > LEARN_BRANCH_MAX_DAYS * 86400:
            stale.append(name)
    return stale


def check_learn(ctx: Context) -> list:
    from link_skills import link_problems

    learn_skill = ctx.loaded.skill_sources().get("learn")
    wanted = {"learn": learn_skill.folder if learn_skill else Path("/nonexistent")}
    results = []
    for agent_id, home in retinue_homes(ctx).items():
        learned = home / "LEARNED.md"
        if not learned.exists():
            continue
        broken = link_problems(home, wanted)
        if broken:
            results.append(Result(
                "learn", RED, f"{agent_id}: skill link {'; '.join(broken)}",
                fix=f"python3 bin/link_skills.py --agent {agent_id}", fix_safe=True,
                agent=agent_id,
            ))  # fmt: skip
            continue
        rules = home / "CLAUDE.md"
        imported = rules.exists() and "@LEARNED.md" in rules.read_text().splitlines()
        count = len(learned.read_text().splitlines())
        stale = stale_learn_branches(ctx, home)
        if not imported:
            results.append(Result(
                "learn", AMBER, f"{agent_id}: LEARNED.md exists but CLAUDE.md does not import it",
                fix=f"python3 bin/learn.py install {home}", agent=agent_id,
            ))  # fmt: skip
        elif count > LEARNED_MAX_LINES:
            results.append(Result(
                "learn", AMBER, f"{agent_id}: LEARNED.md has {count} lines",
                fix="review learnings", agent=agent_id,
            ))  # fmt: skip
        elif stale:
            results.append(Result(
                "learn", AMBER,
                f"{agent_id}: unreviewed for over {LEARN_BRANCH_MAX_DAYS} days: {', '.join(stale)}",
                fix="review learnings", agent=agent_id,
            ))  # fmt: skip
        else:
            results.append(
                Result("learn", GREEN, f"{agent_id}: learning set up", agent=agent_id)
            )
    return results or [Result("learn", GREEN, "no repo has learned lines yet")]
