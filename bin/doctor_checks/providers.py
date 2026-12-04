import datetime

from .core import AMBER, GREEN, RED, Context, Result

PRICES_MAX_AGE_DAYS = 90


def check_providers(ctx: Context) -> list:
    from headless_opencode import folder_mcp_server_names
    from provider_policy import opencode_provider_of, org_providers, roster_problems

    roster = ctx.loaded.roster
    orgs = ctx.loaded.data["orgs"]
    problems = roster_problems(roster, orgs, servers_of=folder_mcp_server_names)
    if problems:
        return [
            Result("providers", RED, f"{p.where}: {p.message}", fix=p.fix)
            for p in problems
        ]
    # The policy check passed, so every org has a well-formed list.
    rows = []
    for org in sorted(orgs):
        listed = org_providers(roster, org) or []
        cells = ", ".join(f"{p} ({opencode_provider_of(p)})" for p in listed)
        rows.append(f"{org}: {cells}")
    summary = "; ".join(rows) or "no orgs listed"
    return [
        Result("providers", GREEN, summary),
        *model_matrix_results(roster),
        *budget_results(ctx),
        *stale_price_results(roster),
        *health_results(ctx),
    ]


def model_matrix_results(roster: dict) -> list:
    from model_tiers import TIERS, provider_index, tier_models
    from opencode_providers import provider_blocks
    from provider_policy import opencode_provider_of

    blocks = provider_blocks(roster)
    results = []
    for provider, record in provider_index(roster).items():
        if not isinstance(record.get("models"), dict) or not record["models"]:
            continue  # names no tiers: delegations keep the agent's model
        fix = f"edit providers.{provider}.models in the instance roster.json"
        cells, missing, invented = [], [], []
        offered = set(
            (blocks.get(opencode_provider_of(provider)) or {}).get("models") or {}
        )
        for tier in TIERS:
            names = tier_models(roster, provider, tier)
            if not names:
                missing.append(tier)
                cells.append(f"{tier} -")
                continue
            if offered:
                invented += [n for n in names if n not in offered]
            cells.append(f"{tier} {', '.join(names)}")
        matrix = "; ".join(cells)
        if invented:
            results.append(Result(
                "providers", RED,
                f"{provider}: {', '.join(invented)} not offered by it "
                f"(it offers {', '.join(sorted(offered))}); {matrix}",
                fix=fix,
            ))  # fmt: skip
        else:
            # A tier left empty is deliberate (free has no smart model, design
            # D4): the walk skips it, so it is reported, not flagged.
            results.append(Result(
                "providers", GREEN,
                f"{provider}: {matrix}"
                + (f" (no {', '.join(missing)})" if missing else ""),
            ))  # fmt: skip
    return results


def budget_results(ctx: Context) -> list:
    providers = ctx.loaded.roster.get("providers") or {}
    budgeted = sorted(
        name
        for name, record in providers.items()
        if isinstance(record, dict) and isinstance(record.get("budget"), dict)
    )
    if not budgeted:
        return []
    try:
        command = ctx.loaded.service("swarm")["budget_command"]
    except (KeyError, TypeError):
        return [Result(
            "providers", AMBER,
            f"{', '.join(budgeted)}: budget set, but services.swarm.budget_command "
            "is not in the instance",
            fix="add services.swarm.budget_command to the instance.json",
        )]  # fmt: skip
    code, out = ctx.run(command)
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    if code != 0:
        detail = lines[0] if lines else "no output"
        return [Result(
            "providers", AMBER,
            f"budget command exited {code} ({detail}); "
            f"run {' '.join(command)} by hand",
            fix="check services.swarm.budget_command in the instance.json",
        )]  # fmt: skip
    if not lines:
        return [Result(
            "providers", AMBER,
            f"budget command printed nothing for {', '.join(budgeted)}",
            fix=f"run {' '.join(command)} by hand",
        )]  # fmt: skip
    return [Result("providers", GREEN, line) for line in lines]


def today() -> datetime.date:
    return datetime.date.today()


def _all_free(prices: dict) -> bool:
    # Zero prices (a model on the operator's own machine) cannot go stale.
    models = prices.get("models") or {}
    return bool(models) and all(
        isinstance(p, dict)
        and not any(p.get(k) for k in ("input", "output", "cache_read"))
        for p in models.values()
    )


def stale_price_results(roster: dict) -> list:
    results = []
    for name, record in roster.get("providers", {}).items():
        prices = record.get("prices")
        if not prices:
            continue
        fix = f"update providers.{name}.prices in the instance roster.json"
        try:
            as_of = datetime.date.fromisoformat(prices["as_of"])
        except (KeyError, TypeError, ValueError):
            results.append(Result(
                "providers", AMBER,
                f"{name}: prices.as_of is missing or not an ISO date", fix=fix,
            ))  # fmt: skip
            continue
        from doctor import today

        age = (today() - as_of).days
        if age > PRICES_MAX_AGE_DAYS and not _all_free(prices):
            results.append(Result(
                "providers", AMBER,
                f"{name}: prices are {age} days old (as of {as_of})", fix=fix,
            ))  # fmt: skip
    return results


def health_results(ctx: Context) -> list:
    """One row per provider with a `health` record: unit, health, first token.

    A provider that is down is amber, not red: the walk skips it and the next
    provider serves, so nothing is broken, only slower or dearer.
    """
    import provider_health
    from model_tiers import TIERS, tier_models
    from opencode_providers import provider_blocks
    from provider_policy import opencode_provider_of

    roster = ctx.loaded.roster
    blocks = provider_blocks(roster)
    results = []
    for provider in sorted(roster.get("providers") or {}):
        record = provider_health.health_record(roster, provider)
        if record is None:
            continue
        cells, down = [], []
        unit = record.get("unit")
        if unit:
            _, state = ctx.run(["systemctl", "--user", "is-active", unit])
            state = (state or "").strip() or "unknown"
            cells.append(f"unit {unit} {state}")
            if state != "active":
                down.append(f"unit {state}")
        why = provider_health.probe(record)
        cells.append(f"health {'ready' if why is None else why}")
        if why:
            down.append("health")
        base = (blocks.get(opencode_provider_of(provider)) or {}).get("options") or {}
        model = next((m for t in TIERS for m in tier_models(roster, provider, t)), None)
        if why is None and base.get("baseURL") and model:
            try:
                seconds = provider_health.first_token_s(base["baseURL"], model)
                cells.append(f"first token {seconds:.1f} s")
            except (OSError, ValueError) as exc:
                cells.append(f"first token failed ({exc})")
                down.append("first token")
        evidence = f"{provider}: " + "; ".join(cells)
        if down:
            fix = (
                f"systemctl --user restart {unit}"
                if unit
                else f"start the server behind providers.{provider}.health.url"
            )
            results.append(
                Result("providers", AMBER, evidence + " (skipped by the walk)", fix=fix)
            )
        else:
            results.append(Result("providers", GREEN, evidence))
    return results
