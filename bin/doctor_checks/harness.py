"""Doctor `harness` area: every agent runs on OpenCode.

Claude Code is retired as a harness (delegation-on-opencode, D2). A record
that still names `claude`, or any harness but `opencode`, is refused at run
time; this area says so before a run does. The fix is a roster edit, which
only the operator makes, so it is never marked safe.
"""

from .core import GREEN, RED, Context, Result, agents


def check_harness(ctx: Context) -> list:
    results = []
    for agent_id, agent in agents(ctx).items():
        named = agent.get("harness", "opencode")
        if named == "opencode":
            continue
        results.append(Result(
            "harness", RED,
            f"names harness {named!r}; OpenCode is the only harness",
            fix=f"edit agents.{agent_id} in roster.json: remove `harness` "
                "or set it to opencode",
            agent=agent_id,
        ))  # fmt: skip
    return results or [Result("harness", GREEN, "every agent runs on OpenCode")]
