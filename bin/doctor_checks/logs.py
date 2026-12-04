import datetime

import ledger

from .core import AMBER, GREEN, RED, Context, Result, read_json, state_root

LOGS_FIX = (
    "run `python3 migrations/log_ids.py plan` in the instance and show its counts"
)


def _counts(fields: dict) -> str:
    return ", ".join(f"{name} {count}" for name, count in sorted(fields.items()))


def check_logs(ctx: Context) -> list:
    loaded = ctx.loaded
    tz = loaded.timezone()
    now = datetime.datetime.now(tz)
    known = loaded.roster["agents"]
    shared = state_root(ctx)
    bases = {
        "ledger": shared / ledger.LEDGER_DIR,
        "delegations": shared / "delegations",
    }
    persona = {"red": 0, "amber": 0}  # rows naming a non-roster agent
    fields: dict = {"red": {}, "amber": {}}  # level -> log name -> count of such rows
    unattributed: dict = {}  # org -> [rows, summed cost]
    legacy = []
    for name, base in bases.items():
        rows = ledger.read_window(base, ledger.recent_window(now, tz), now, tz)
        for row in rows:
            agent = row.get("agent")
            if agent and agent not in known:
                org = row.get("org") or str(agent).rpartition("@")[2]
                level = "amber" if loaded.persona_titles(org) else "red"
                persona[level] += 1
                counted = fields[level]
                counted[name] = counted.get(name, 0) + 1
            if row.get("unattributed") or not agent:
                org = str(row.get("org") or "")
                count, cost = unattributed.get(org, [0, 0.0])
                paid = row.get("cost_usd")
                unattributed[org] = [
                    count + 1,
                    cost + (paid if isinstance(paid, (int, float)) else 0.0),
                ]
        if ledger.legacy_path(base).exists():
            legacy.append(ledger.legacy_path(base).name)

    results = []
    if persona["red"]:
        results.append(Result(
            "logs", RED,
            f"{persona['red']} row(s) name a non-roster agent under an org "
            f"without persona_titles ({_counts(fields['red'])})",
            fix=LOGS_FIX,
        ))  # fmt: skip
    if persona["amber"]:
        results.append(Result(
            "logs", AMBER,
            f"{persona['amber']} row(s) name a non-roster agent ({_counts(fields['amber'])})",
            fix=LOGS_FIX,
        ))  # fmt: skip
    if unattributed:
        by_org = ", ".join(
            f"{org or 'no org'} {count} row(s) ${cost:.2f}"
            for org, (count, cost) in sorted(unattributed.items())
        )
        results.append(Result(
            "logs", AMBER, f"unattributed spend: {by_org}", fix=LOGS_FIX,
        ))  # fmt: skip
    registry = read_json(shared / "spawned.json", {})
    bare = sum(1 for entry in registry.values() if "agent" not in (entry or {}))
    if bare:
        results.append(Result(
            "logs", AMBER, f"{bare} registry line(s) with no agent field", fix=LOGS_FIX,
        ))  # fmt: skip
    if legacy:
        results.append(Result(
            "logs", AMBER, f"legacy single file still present: {', '.join(legacy)}",
            fix=LOGS_FIX,
        ))  # fmt: skip
    return results or [
        Result("logs", GREEN, "run logs name roster ids; no legacy file")
    ]
