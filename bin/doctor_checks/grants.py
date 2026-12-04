import re
from pathlib import Path

from .core import AMBER, GREEN, RED, Context, Result, agents

INTERPRETER = re.compile(r"^Bash(\((python3?|node|bash|sh|perl|uv run)\b.*\))?$")


def check_grants(ctx: Context) -> list:
    from grants import GrantError, load_grants

    try:
        records = load_grants(ctx.home)
    except GrantError as exc:
        return [Result("grants", RED, str(exc), fix="restore grants.json from git")]
    results = []
    roster = agents(ctx)
    for record in records:
        agent_id = record["agent"]
        if agent_id not in roster:
            results.append(Result(
                "grants", AMBER, f"grant {record['id']} names unknown agent {agent_id}",
                fix=f"python3 bin/grant.py remove {record['id']} (needs approval)",
            ))  # fmt: skip
            continue
        if not Path(record["path"]).is_dir():
            results.append(Result(
                "grants", AMBER, f"grant {record['id']}: {record['path']} is gone",
                fix=f"python3 bin/grant.py remove {record['id']} (needs approval)",
                agent=agent_id,
            ))  # fmt: skip
            continue
        loose = [t for t in roster[agent_id].get("allowed_tools", [])
                 if INTERPRETER.match(t)]  # fmt: skip
        if loose and record.get("accepted"):
            # The operator accepted the interpreter risk in writing.
            results.append(Result(
                "grants", GREEN,
                f"grant {record['id']} with {', '.join(loose)}: accepted "
                f"({record['accepted']})",
                agent=agent_id,
            ))  # fmt: skip
        elif loose:
            results.append(Result(
                "grants", AMBER,
                f"grant {record['id']} with {', '.join(loose)}: interpreter "
                "writes bypass the grant check",
                fix="narrow Bash to named scripts, or run the agent in the sandbox",
                agent=agent_id,
            ))  # fmt: skip
        else:
            results.append(
                Result("grants", GREEN, f"grant {record['id']} ok", agent=agent_id)
            )
    return results or [Result("grants", GREEN, "no grants")]
