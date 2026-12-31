import time
from pathlib import Path

import front_opencode
import instance
import mail_deliver
import oc_org_config
import product
import session_spend

from .core import AMBER, GREEN, RED, Context, Result, agents

DELIVERY_STALE_SECONDS = 600
# The unit of the server retinue no longer runs (est-6).
OLD_SERVER_UNIT = product.unit("opencode.service")


def _binary_line(ctx: Context) -> Result:
    """One line for the OpenCode binary the shell entry points would run."""
    try:
        binary = ctx.loaded.opencode_bin()
    except instance.InstanceError as exc:
        return Result("opencode", RED, str(exc), fix="correct `opencode.bin` in instance.json")  # fmt: skip
    if binary is None:
        return Result(
            "opencode", RED, "no opencode binary for shell entry points",
            fix="set `opencode.bin` in instance.json or put opencode on PATH",
        )  # fmt: skip
    return Result("opencode", GREEN, f"binary {binary}")


def _websearch_lines(ctx: Context) -> list:
    """Warn when an OpenCode agent lists WebSearch but no provider is set.

    OpenCode's own web search needs a provider; with none, the engine turns
    the tool off in every run, so the agent's WebSearch is silently absent.
    """
    if ctx.loaded.opencode_websearch():
        return []
    names = sorted(
        agent_id
        for agent_id, agent in agents(ctx).items()
        if isinstance(agent, dict)
        and agent.get("harness", "opencode") == "opencode"
        and "WebSearch" in (agent.get("allowed_tools") or [])
    )
    if not names:
        return []
    return [Result(
        "opencode", AMBER,
        f"web search is off for OpenCode runs; WebSearch is listed by {', '.join(names)}",
        fix="set `opencode.websearch` in instance.json (queries leave the machine "
        "for that service), or fetch search pages with WebFetch",
    )]  # fmt: skip


def check_opencode(ctx: Context) -> list:
    """What the front-end starts, and the timers beside it. A stopped OpenCode
    is no fault. Which binary the front-end's provider names is not readable
    from here, so it is not checked."""
    results = []
    try:
        front_opencode.pinned_binary(ctx.loaded)
        for plugin in (
            front_opencode.DEFAULT_PLUGIN_DIR,
            front_opencode.RETINUE_PLUGIN_DIR,
        ):
            if not Path(plugin).is_dir():
                raise front_opencode.Refused(f"plugin missing: {plugin}")
    except (front_opencode.Refused, instance.InstanceError, OSError) as exc:
        results.append(Result("opencode", RED, f"the wrapper would refuse: {exc}"))
    else:
        results.append(Result("opencode", GREEN, "the wrapper would start"))
    results.append(_binary_line(ctx))
    if (ctx.unit_dir / OLD_SERVER_UNIT).exists():
        results.append(Result(
            "opencode", AMBER, "the old server unit is still installed",
            fix=f"systemctl --user disable --now {OLD_SERVER_UNIT}, then remove it",
        ))  # fmt: skip
    stamp = mail_deliver.stamp_file(ctx.loaded)
    name = f"{ctx.loaded.unit_prefix()}-mail.timer"
    age = time.time() - stamp.stat().st_mtime if stamp.exists() else None
    if age is None or age > DELIVERY_STALE_SECONDS:
        results.append(Result(
            "opencode", AMBER, f"mail delivery has not run in ten minutes ({name})",
            fix=f"systemctl --user status {name}; python3 bin/mail_deliver.py install",
        ))  # fmt: skip
    else:
        results.append(Result("opencode", GREEN, "mail delivery ran"))
    spend = session_spend.read_state(ctx.state_dir / session_spend.STATE_FILE.name)
    if spend.get("error"):
        results.append(Result(
            "opencode", AMBER, f"spend tick failed: {spend['error']}",
            fix="journalctl --user -u retinue-spend -n 20",
        ))  # fmt: skip
    else:
        results.append(Result("opencode", GREEN, "spend recorded"))

    results.extend(_websearch_lines(ctx))
    for org_root in oc_org_config.org_roots(ctx.loaded.roster, ctx.loaded.repo_root()):
        path = oc_org_config.config_path(org_root)
        if not oc_org_config.has_skills(path):
            results.append(Result(
                "opencode", AMBER, f"{org_root.name}: no skills entry",
                fix=f"python3 bin/oc_org_config.py {org_root}",
            ))  # fmt: skip
        # Without the mirror no OpenCode run below the org sees its rules.
        state = oc_org_config.mirror_state(org_root)
        if state in ("missing", "stale", "broken"):
            results.append(Result(
                "opencode", AMBER, f"{org_root.name}: org AGENTS.md {state}",
                fix=f"python3 bin/oc_org_config.py {org_root}",
            ))  # fmt: skip

    return results
