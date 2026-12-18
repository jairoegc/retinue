import datetime
from pathlib import Path

import instance
import ledger

from .core import AMBER, GREEN, RED, Context, Result, agents, read_json, state_root

FAILURE_STREAK = 3


def failure_streaks(log: Path, now: datetime.datetime, tz) -> dict:
    # `log` is the delegation log's monthly folder: this month and the last
    # (read oldest first), so a streak can count across a month boundary.
    streaks = {}
    rows = ledger.read_window(log, ledger.recent_window(now, tz), now, tz)
    for row in rows:
        agent = row.get("agent")
        if row.get("error"):
            count, _ = streaks.get(agent, (0, None))
            streaks[agent] = (count + 1, row["error"])
        else:
            streaks[agent] = (0, None)
    return streaks


def role_text_results(ctx: Context) -> list:
    # A role that ships role.md is only in force if the agent's home imports it,
    # from the source the catalog chose (instance, agent repo or engine).
    results = []
    for agent_id, agent in agents(ctx).items():
        role = ctx.loaded.catalog.get(agent.get("role"))
        if role is None or role.role_md is None or not agent.get("home"):
            continue
        home = Path(agent["home"]).expanduser()
        claude_md = home / "CLAUDE.md"
        text = claude_md.read_text() if claude_md.exists() else ""
        imported = {line.strip() for line in text.splitlines()}
        target = role.role_md
        # D7: the engine's role text is imported through <opt>/engine/current
        # when the engine is adopted, never through a version folder.
        if target.is_relative_to(instance.ENGINE_HOME):
            target = instance.engine_dir(ctx.home) / target.relative_to(instance.ENGINE_HOME)  # fmt: skip
        tilde = str(target).replace(str(Path.home()), "~", 1)
        if f"@{tilde}" in imported or f"@{target}" in imported:
            continue
        # A repo's own role text (role_md) is imported relative to the repo,
        # so the repo works without retinue.
        if role.role_md.is_relative_to(home) and (
            f"@{role.role_md.relative_to(home)}" in imported
        ):
            continue
        # Another source's copy of the same role text: the role moved.
        suffix = f"/roles/{role.name}/{role.role_md.name}"
        stale = sorted(
            line for line in imported if line.startswith("@") and line.endswith(suffix)
        )
        if stale:
            results.append(Result(
                "agents", RED,
                f"{agent.get('role')} role text is imported from another copy "
                f"({role.source} has it now)",
                fix=f"replace the line `{stale[0]}` with `@{tilde}` in {claude_md}",
                agent=agent_id,
            ))  # fmt: skip
            continue
        line = (
            role.role_md.relative_to(home)
            if role.role_md.is_relative_to(home)
            else tilde
        )
        results.append(Result(
            "agents", RED, f"{agent.get('role')} role text is not imported",
            fix=f"add the line `@{line}` to {claude_md}",
            agent=agent_id,
        ))  # fmt: skip
    return results


def check_agents(ctx: Context) -> list:
    results = role_text_results(ctx)
    tz = ctx.loaded.timezone()
    log = state_root(ctx) / "delegations"
    for agent_id, (count, error) in failure_streaks(
        log, datetime.datetime.now(tz), tz
    ).items():
        if count >= FAILURE_STREAK:
            results.append(Result(
                "agents", AMBER, f"last {count} delegations failed ({error})",
                fix="run doctor --deep; check the connectors this agent reads",
                agent=agent_id,
            ))  # fmt: skip
    jobs = read_json(state_root(ctx) / "schedule.json", {}).get("jobs", {})
    for job_id, job in jobs.items():
        if job.get("unreadable_streak", 0) >= FAILURE_STREAK:
            kind = job.get("kind", "check")
            results.append(Result(
                "agents", AMBER,
                f"{kind} {job_id} unreadable {job['unreadable_streak']} runs in a row",
                fix=("read the routine's last report; check its agent's tools and grants"
                     if kind == "routine"
                     else "re-authorise the connector the check reads"),
                agent=job.get("agent"),
            ))  # fmt: skip
    return results or [Result("agents", GREEN, "no failure streaks")]
