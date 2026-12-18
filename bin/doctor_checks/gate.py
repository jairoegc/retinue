import json
import os
import re
from pathlib import Path

from .core import AMBER, GREEN, RED, Context, Result, agents, read_json

HOOK_FILE = re.compile(r"""[^\s"']+\.py""")


def hook_files(settings: dict) -> list:
    files = []
    for groups in settings.get("hooks", {}).values():
        for group in groups:
            for hook in group.get("hooks", []):
                for raw in HOOK_FILE.findall(hook.get("command", "")):
                    files.append(Path(os.path.expanduser(raw.replace("$HOME", "~"))))
    return files


def matcher_covers(matcher: str | None, tool: str) -> bool:
    # Claude Code matchers: empty or "*" match every tool, else a regex.
    if matcher in (None, "", "*"):
        return True
    try:
        return re.fullmatch(matcher, tool) is not None
    except re.error:
        return False


def external_writes_skip_bash(settings: dict) -> bool:
    groups = settings.get("hooks", {}).get("PreToolUse", [])
    matchers = [
        g.get("matcher") for g in groups
        if any("guard_external_writes" in h.get("command", "") for h in g.get("hooks", []))
    ]  # fmt: skip
    return bool(matchers) and not any(matcher_covers(m, "Bash") for m in matchers)


def check_gate(ctx: Context) -> list:
    from runtime import GATE_HOOKS, OPENCODE_PLUGIN_DIR, harness  # the gate's contract

    results = []
    for agent_id, agent in agents(ctx).items():
        if not agent.get("delegable"):
            continue
        home = Path(agent["home"]).expanduser()
        if not home.exists():
            results.append(Result("gate", RED, f"{home} doesn't exist", agent=agent_id))
            continue
        if harness(agent) == "opencode":
            # The plugin, not the hooks, gates this harness; each run's
            # canary proves it live.
            plugin = OPENCODE_PLUGIN_DIR / "plugin.ts"
            if plugin.exists():
                results.append(
                    Result("gate", GREEN, "gate plugin present", agent=agent_id)
                )
            else:
                results.append(Result(
                    "gate", RED, f"gate plugin missing: {plugin}",
                    fix="restore the engine's gate/opencode/ plugin",
                    agent=agent_id,
                ))  # fmt: skip
            continue
        settings_paths = [
            home / ".claude/settings.json",
            home / ".claude/settings.local.json",
        ]
        texts = {p: p.read_text() for p in settings_paths if p.exists()}
        missing = [h for h in GATE_HOOKS if not any(h in t for t in texts.values())]
        if missing:
            results.append(Result(
                "gate", RED, f"gate not installed ({', '.join(missing)} missing)",
                fix=f"merge the gate's hooks into {home}/.claude/settings.local.json",
                agent=agent_id,
            ))  # fmt: skip
            continue
        absent = [
            str(f) for p, t in texts.items()
            for f in hook_files(read_json(p, {})) if not f.exists()
        ]  # fmt: skip
        if any(external_writes_skip_bash(read_json(p, {})) for p in texts):
            # Found live 2026-10-19: with `mcp__.*` alone, git push and gh pr
            # never reach the gate's shell rules.
            results.append(Result(
                "gate", RED, "external-write hook doesn't run on Bash: pushes pass",
                fix=f"add |Bash to that hook's matcher in {home}/.claude/",
                agent=agent_id,
            ))  # fmt: skip
            continue
        stale = [
            f for p in texts for f in hook_files(read_json(p, {}))
            if f.parent == ctx.engine_home / "gate" and f.parent != _live_gate()
        ]  # fmt: skip
        if absent:
            results.append(Result(
                "gate", RED, f"hook file missing: {', '.join(absent)}",
                fix="point the hooks at the gate checkout: python3 bin/migrate_gate_hooks.py apply",
                agent=agent_id,
            ))  # fmt: skip
        elif stale:
            # gate-standalone 6.2: still works (the engine keeps its copy for
            # rollback), but runs code the pin no longer vouches for.
            results.append(Result(
                "gate", AMBER, "hooks run the engine's old gate/ copy, not the gate checkout",
                fix=f"python3 bin/migrate_gate_hooks.py apply {home}",
                agent=agent_id,
            ))  # fmt: skip
        else:
            results.append(Result("gate", GREEN, "gate installed", agent=agent_id))
    results.extend(check_gate_policy(ctx))
    results.extend(check_twg_map(ctx))
    results.extend(check_front_end_fence(ctx))
    results.extend(check_approval_cards(ctx))
    results.extend(check_headless_sandbox(ctx))
    results.extend(check_gate_pin(ctx))
    return results


def check_headless_sandbox(ctx: Context, available=None) -> list:
    """Headless runs in a bubblewrap sandbox (headless-run-sandbox).

    Off is green while the switch defaults off (rollout, D6), and says
    whether bwrap would work. On with bwrap unusable is red: every
    delegation and routine fails to start.
    """
    import sandbox

    if ctx.loaded is None:
        return []
    gate = ctx.loaded.data.get("services", {}).get("gate", {})
    reason = (available or sandbox.available)()
    if gate.get("headless_sandbox") is not True:
        state = "bwrap works here" if reason is None else reason
        return [Result("gate", GREEN, f"headless sandbox off ({state})")]
    if reason is not None:
        return [Result(
            "gate", RED, f"headless sandbox on but unusable: {reason}",
            fix="install bubblewrap (apt install bubblewrap) or turn the switch off",
        )]  # fmt: skip
    return [Result("gate", GREEN, "headless runs start in a bubblewrap sandbox")]


def check_gate_pin(ctx: Context) -> list:
    """The gate repo this engine pins (gate-standalone 1.2).

    Red when no gate is found and the engine's bundled gate/ runs instead
    (engine-release-install F1); amber when the gate is off its pin.
    """
    import gate_pin

    if gate_pin.runs_bundled(engine_dir=ctx.engine_home):
        # engine-release-install F1: an installed engine has no gate beside
        # it, and the fallback runs the engine's older gate/ unnoticed.
        where = gate_pin.gate_dir(engine_dir=ctx.engine_home)
        return [Result(
            "gate", RED,
            f"no gate at {where}: the engine's own older gate/ runs, not the pinned gate",
            fix=f"install the pinned gate there, or set {gate_pin.GATE_DIR_ENV}",
        )]  # fmt: skip
    answers = gate_pin.compare(ctx.engine_home)
    default = "check out the pinned gate, or pin it: python3 bin/gate_pin.py set"
    return [
        Result(
            "gate",
            GREEN if ok else AMBER,
            line,
            fix=None if ok else (fix[0] if fix else default),
        )
        for ok, line, *fix in answers
    ]


def check_gate_policy(ctx: Context) -> list:
    """Whether the gate's policy file equals a fresh generation (gate-standalone 3.2).

    Missing or stale, the guards fail closed: external writes, grants and
    state writes are denied until it is rewritten.
    """
    import gate_policy

    try:
        fresh = gate_policy.current(ctx.home)
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        return [Result(
            "gate", RED, f"gate policy can't be generated: {exc}",
            fix="fix the instance, then run " + gate_policy.regenerate(ctx.home),
        )]  # fmt: skip
    path = gate_policy.policy.policy_path()
    if not fresh:
        state = "missing" if not path.exists() else "stale"
        return [Result(
            "gate", RED, f"gate policy {state} at {path}: the guards fail closed",
            fix=gate_policy.regenerate(ctx.home),
        )]  # fmt: skip
    return [Result("gate", GREEN, "gate policy current")]


def check_twg_map(ctx: Context) -> list:
    """When the instance scopes `twg`, whether the gate can read its map.

    No map means every twg call needs approval: safe, but reads stall.
    """
    import shutil
    import sys

    if "twg" not in ctx.loaded.scoped_clis():
        return []
    binary = shutil.which("twg")
    if binary is None:
        return [Result("gate", AMBER, "twg is scoped but not installed")]
    gate_dir = str(_live_gate())
    if gate_dir not in sys.path:
        sys.path.insert(0, gate_dir)
    import twg  # the gate's own parser

    code, out = ctx.run([binary, "help-map", "--all", "-o", "json"])
    start = out.find("{") if code == 0 else -1
    try:
        paths = twg.parse_map(json.loads(out[start:])) if start >= 0 else None
    except ValueError:
        paths = None
    if not paths:
        return [Result(
            "gate", RED, "twg help-map gives no usable map: every twg call needs approval",
            fix="check `twg help-map --all -o json`; the gate's parser is gate/twg.py",
        )]  # fmt: skip
    reads = sum(1 for access in paths.values() if access == "read")
    return [Result("gate", GREEN, f"twg map: {reads} read of {len(paths)} commands")]


def check_front_end_fence(ctx: Context) -> list:
    """Whether the gate refuses every front-end store and CLI (gate-fence-t3).

    Probes the secrets guard in-process with one read per store and one run
    of each refused program; nothing touches the real folders.
    """
    import shutil

    import gate_policy

    approval_cards = _gate_module("approval_cards")
    gaps = approval_cards.fence_gaps()
    if gaps:
        return [Result(
            "gate", RED,
            "front-end fence open: " + ", ".join(gaps),
            fix="restore FRONT_END_STORES / REFUSED_PROGRAMS in bin/gate_policy.py,"
            " then " + gate_policy.regenerate(ctx.home),
        )]  # fmt: skip
    installed = [name for name in gate_policy.REFUSED_PROGRAMS if shutil.which(name)]
    note = f" ({', '.join(installed)} installed)" if installed else ""
    return [Result("gate", GREEN, f"front-end stores and CLIs refused{note}")]


def _live_gate() -> Path:
    import gate_pin

    return gate_pin.live_gate_dir(engine_dir=Path(__file__).resolve().parents[2])


def _gate_module(name: str):
    """A module of the gate/ that runs (the hooks' own code, not a copy)."""
    import importlib
    import sys

    gate_dir = str(_live_gate())
    if gate_dir not in sys.path:
        sys.path.insert(0, gate_dir)
    return importlib.import_module(name)


def check_approval_cards(ctx: Context) -> list:
    """Approval cards (gate-approval-cards): switch, fence, this week's answers.

    On with the fence open is red: the plugin keeps the cards off, so the
    switch says one thing and the gate does another.
    """
    import time

    approval_cards = _gate_module("approval_cards")
    common = _gate_module("common")
    if not approval_cards.switch_on(common.policy_or_none()):
        return [Result("gate", GREEN, "approval cards off: approvals are typed")]
    gaps = approval_cards.fence_gaps()
    if gaps:
        return [Result(
            "gate", RED,
            "approval cards switched on but the fence is open (" + ", ".join(gaps)
            + "): the plugin keeps them off",
            fix="close the fence first, or set services.gate.approval_cards to false"
            " and regenerate the gate policy",
        )]  # fmt: skip
    week = approval_cards.outcomes_since(
        time.time() - 7 * 24 * 3600, approval_cards.CARDS_LOG
    )
    counts = ", ".join(f"{n} {outcome}" for outcome, n in week.items() if n)
    return [Result(
        "gate", GREEN,
        "approval cards on" + (f"; this week {counts}" if counts else "; none this week"),
    )]  # fmt: skip
