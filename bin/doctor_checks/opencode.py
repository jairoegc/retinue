import time
from pathlib import Path

import front_end
import front_opencode
import instance
import mail_deliver
import oc_org_config
import oc_service
import session_spend

from .core import AMBER, GREEN, RED, Context, Result, agents


def _binary_line(shell_bin, unit_binary: str) -> Result:
    """One line for the OpenCode binary the shell entry points would run.

    Args:
        shell_bin: the resolved Path, or None when nothing resolves.
        unit_binary: the binary the unit's ExecStart names, "" when it names
            none.
    """
    if shell_bin is None:
        # The unit still runs, so the fix can name the binary it already uses.
        fix = (
            f"set `opencode.bin` in instance.json to {unit_binary}"
            if unit_binary
            else "set `opencode.bin` in instance.json or put opencode on PATH"
        )
        return Result("opencode", RED, "no opencode binary for shell entry points", fix=fix)  # fmt: skip
    # A PATH symlink to the unit's binary is the same binary, not a mismatch.
    if unit_binary and Path(unit_binary).resolve() != Path(shell_bin).resolve():
        return Result(
            "opencode", AMBER, f"shell runs {shell_bin}, unit runs {unit_binary}",
            fix=f"set `opencode.bin` in instance.json to {unit_binary}",
        )  # fmt: skip
    return Result("opencode", GREEN, f"binary {shell_bin}")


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


DELIVERY_STALE_SECONDS = 600


def _check_managed(ctx: Context) -> list:
    """The area while the front-end runs OpenCode (est-6). A stopped OpenCode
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
    if (ctx.unit_dir / oc_service.UNIT_NAME).exists():
        results.append(Result(
            "opencode", AMBER, "the old server unit is still installed",
            fix=f"systemctl --user disable --now {oc_service.UNIT_NAME}",
        ))  # fmt: skip
    stamp = mail_deliver.stamp_file(ctx.loaded)
    name = f"{ctx.loaded.unit_prefix()}-mail.timer"
    age = time.time() - stamp.stat().st_mtime if stamp.exists() else None
    if age is None or age > DELIVERY_STALE_SECONDS:
        results.append(Result(
            "opencode", AMBER, f"mail delivery has not run in ten minutes ({name})",
            fix=f"systemctl --user status {name}",
        ))  # fmt: skip
    else:
        results.append(Result("opencode", GREEN, "mail delivery ran"))
    return results


def check_opencode(ctx: Context) -> list:
    if ctx.loaded is not None and front_end.managed(ctx.loaded.data):
        return _check_managed(ctx)
    unit = oc_service.UNIT_NAME
    unit_path = ctx.unit_dir / unit
    if not unit_path.exists():
        return [Result(
            "opencode", RED, "no server unit installed",
            fix="python3 bin/oc_service.py install",
        )]  # fmt: skip

    results = []
    _, state = ctx.run(["systemctl", "--user", "is-active", unit])
    if state == "active":
        results.append(Result("opencode", GREEN, f"{unit} active"))
    else:
        results.append(Result(
            "opencode", RED, f"{unit} is {state or 'not running'}",
            fix=f"systemctl --user restart {unit}", fix_safe=True,
        ))  # fmt: skip

    unit_text = unit_path.read_text()
    host, _ = oc_service.parse_unit_address(unit_text)
    # The unit names an exact binary under a version directory; that directory
    # is the pin. A binary reporting another version is a silent upgrade.
    pin, binary = oc_service.parse_unit_binary(unit_text)

    # Shell entry points (delegation, opening a session, the installer) resolve
    # the binary through the instance; the unit pins its own. Two answers to
    # "which opencode" is how a server runs while every delegation refuses.
    try:
        shell_bin = ctx.loaded.opencode_bin()
    except instance.InstanceError as exc:
        results.append(Result(
            "opencode", RED, str(exc),
            fix="correct `opencode.bin` in instance.json",
        ))  # fmt: skip
    else:
        results.append(_binary_line(shell_bin, binary))

    if pin and binary:
        code, out = ctx.run([binary, "--version"])
        actual = out.split()[-1].removeprefix("v") if code == 0 and out else ""
        if actual and actual != pin:
            results.append(Result(
                "opencode", RED, f"unit pins {pin}, binary reports {actual}",
                fix="reinstall the pinned build, then `oc_service.py install`",
            ))  # fmt: skip
    code, out = ctx.run(["tailscale", "ip", "-4"])
    address = out.split()[0] if code == 0 and out.strip() else ""
    if address and address != host:
        results.append(Result(
            "opencode", RED, f"unit binds {host}, tailscale is {address}",
            fix="python3 bin/oc_service.py install",
        ))  # fmt: skip
    elif address:
        results.append(Result("opencode", GREEN, f"bound to {host}"))

    record = oc_service.read_state(ctx.state_dir / oc_service.STATE_FILE.name)
    if not record.get("ok"):
        results.append(Result(
            "opencode", AMBER, "the health tick has no good record",
            fix="journalctl --user -u retinue-health -n 20",
        ))  # fmt: skip
    elif record.get("session"):
        title = record.get("title") or "session"
        results.append(Result("opencode", GREEN, f"orchestrator {title} recorded"))
    else:
        # No session is opened for the operator at start (D4): the first one
        # he opens is what sets mail delivery up.
        results.append(Result("opencode", GREEN, "server answers, no session open"))

    # A unit still enabled after the cutover splits the operator's attention
    # between two worlds: that is the failure, not a detail.
    spend = session_spend.read_state(ctx.state_dir / session_spend.STATE_FILE.name)
    if spend.get("error"):
        results.append(Result(
            "opencode", AMBER, f"spend tick failed: {spend['error']}",
            fix="journalctl --user -u retinue-spend -n 20",
        ))  # fmt: skip
    else:
        results.append(Result("opencode", GREEN, "spend recorded"))

    if ctx.loaded is not None:
        results.extend(_websearch_lines(ctx))
        for org_root in oc_org_config.org_roots(
            ctx.loaded.roster, ctx.loaded.repo_root()
        ):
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
