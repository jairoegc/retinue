import os
import re
from pathlib import Path

from instance import InstanceError, engine_dir

from .core import AMBER, GREEN, RED, Context, Result, agents, read_json

REQUIRED_PROMPTS = ("delegation-note", "handoff-note", "check", "dev-task")

EXTERNAL_IMPORT = re.compile(r"^@(~|/)", re.MULTILINE)


def check_instance(ctx: Context) -> list:
    if ctx.loaded is None:
        return [Result("instance", RED, ctx.problem, fix=ctx.problem)]
    results = [
        Result("instance", GREEN, f"{ctx.home} loads, {len(agents(ctx))} agents")
    ]
    prompts = list(REQUIRED_PROMPTS)
    if ctx.loaded.brief:
        prompts.append("brief-session")
        prompts += [c["prompt"] for c in ctx.loaded.brief.get("agents", {}).values()]
    for name in prompts:
        if not (ctx.home / "prompts" / f"{name}.txt").exists():
            results.append(Result(
                "instance", RED, f"prompts/{name}.txt missing",
                fix=f"write {ctx.home}/prompts/{name}.txt (see instance.example)",
            ))  # fmt: skip
    results += check_release(ctx)
    if ctx.home != ctx.engine_home:
        link = ctx.home / "bin"
        if not (link.is_symlink() and link.resolve() == ctx.engine_home / "bin"):
            results.append(Result(
                "instance", RED, f"{link} is not a link to the engine's bin",
                fix=f"ln -sfn {engine_dir(ctx.home) / 'bin'} {link}",
            ))  # fmt: skip
    return results


def check_release(ctx: Context) -> list:
    """release.json (engine-release-install 2.4): readable, each adopted
    version is what `current` points at, and a dev checkout is amber."""
    import release

    path = ctx.home / release.FILE_NAME
    try:
        data = release.read(path)
    except release.ReleaseError as exc:
        return [Result(
            "instance", RED, f"{exc}: the gate falls back to the folder beside the engine",
            fix=f"fix {path} (see bin/release.py), or roll back with git",
        )]  # fmt: skip
    if data is None:
        return []
    results = []
    for name, entry in sorted(data["products"].items()):
        if entry.get("dev"):
            results.append(Result(
                "instance", AMBER, f"{name} runs from the checkout {entry['dev']}, not a release",
                fix=f"python3 bin/adopt.py {name} --no-dev",
            ))  # fmt: skip
            continue
        current = release.opt_dir(data) / name / release.CURRENT
        target = os.readlink(current) if current.is_symlink() else None
        if target != entry["version"] or not current.exists():
            results.append(Result(
                "instance", RED,
                f"{name} {entry['version']} is adopted, but {current} points at {target or 'nothing'}",
                fix=f"python3 bin/adopt.py {name} {entry['version']}",
            ))  # fmt: skip
        else:
            results.append(Result("instance", GREEN, f"{name} {entry['version']} adopted and current"))  # fmt: skip
    return results


def check_instructions(ctx: Context) -> list:
    return (
        check_external_import(ctx)
        + check_mirrors(ctx)
        + check_roster_table(ctx)
        + check_budget(ctx)
        + check_cards(ctx)
    )


def check_budget(ctx: Context) -> list:
    # Design D9: the orchestrator's flattened instructions, against the
    # instance's `instructions.max_bytes`. No budget, nothing to report.
    from agents_md import InstructionsError, flattened_bytes

    claude_md = ctx.home / "CLAUDE.md"
    if ctx.loaded is None or not claude_md.exists():
        return []
    try:
        budget = ctx.loaded.instructions_max_bytes()
    except InstanceError as exc:
        return [Result(
            "instructions", AMBER, f"budget not checked: {exc}",
            fix="set instructions.max_bytes in instance.json to a byte count",
        )]  # fmt: skip
    if budget is None:
        return []
    try:
        size = flattened_bytes(claude_md)
    except InstructionsError as exc:
        return [Result("instructions", AMBER, f"budget not checked: {exc}")]
    if size <= budget:
        return [Result(
            "instructions", GREEN, f"instructions {size} of {budget} bytes"
        )]  # fmt: skip
    return [Result(
        "instructions", AMBER,
        f"flattened instructions are {size} bytes, over the budget {budget}",
        fix="move rarely used procedures into cards, or raise "
            "instructions.max_bytes in instance.json",
    )]  # fmt: skip


def check_cards(ctx: Context) -> list:
    # A card named in the orchestrator's instructions must exist under the
    # instance home (convention in agents_md.py's header).
    from agents_md import (
        InstructionsError,
        compile_instructions,
        missing_cards,
        named_cards,
    )

    claude_md = ctx.home / "CLAUDE.md"
    try:
        text = compile_instructions(claude_md) if claude_md.exists() else ""
    except InstructionsError:
        return []  # the mirror and budget checks already name the cause
    named = named_cards(text)
    if not named:
        return []
    missing = missing_cards(text, ctx.home)
    if not missing:
        return [Result("instructions", GREEN, f"{len(named)} named cards present")]
    return [
        Result(
            "instructions", AMBER, f"named card {path} does not exist",
            fix=f"write {ctx.home / path}, or drop its line from CLAUDE.md",
        )
        for path in missing
    ]  # fmt: skip


def check_roster_table(ctx: Context) -> list:
    import roster_table

    claude_md = ctx.home / "CLAUDE.md"
    if not claude_md.exists():
        return [Result("instructions", GREEN, "no CLAUDE.md, so no roster table")]
    regen = f"python3 bin/roster_table.py {claude_md} --write"
    try:
        status = roster_table.state(claude_md)
    except roster_table.RosterTableError as exc:
        return [Result(
            "instructions", AMBER, f"roster table cannot be rendered: {exc}",
            fix=f"fix the cause above, then {regen}",
        )]  # fmt: skip
    if status == "current":
        return [Result("instructions", GREEN, "roster table current")]
    if status == "missing":
        return [Result(
            "instructions", AMBER, "CLAUDE.md has no roster table markers",
            fix=f"add {roster_table.BEGIN} and {roster_table.END} where the table "
                f"goes, then {regen}",
        )]  # fmt: skip
    return [Result(
        "instructions", AMBER, "roster table in CLAUDE.md is stale",
        fix=regen,
    )]  # fmt: skip


def check_mirrors(ctx: Context) -> list:
    from agents_md import InstructionsError, is_generated_mirror, render_mirror

    results = []
    for agent_id, agent in agents(ctx).items():
        home = Path(agent["home"]).expanduser()
        claude_md, mirror = home / "CLAUDE.md", home / "AGENTS.md"
        try:
            if not (claude_md.is_file() and is_generated_mirror(mirror.read_text())):
                continue
            if mirror.read_text() == render_mirror(claude_md):
                continue
        except (OSError, UnicodeDecodeError):
            continue  # no mirror, or unreadable: nothing of ours to report
        except InstructionsError as exc:
            results.append(Result(
                "instructions", AMBER, f"{agent_id}: AGENTS.md not checked: {exc}",
                agent=agent_id,
            ))  # fmt: skip
            continue
        results.append(Result(
            "instructions", AMBER, f"{agent_id}: AGENTS.md mirror is stale",
            fix=f"python3 bin/agents_md.py {claude_md} -o {mirror}", agent=agent_id,
        ))  # fmt: skip
    return results


def check_external_import(ctx: Context) -> list:
    claude_md = ctx.home / "CLAUDE.md"
    text = claude_md.read_text() if claude_md.exists() else ""
    if not EXTERNAL_IMPORT.search(text):
        return [Result("instructions", GREEN, "no external import to approve")]
    project = read_json(ctx.claude_json, {}).get("projects", {}).get(str(ctx.home), {})
    approved = project.get("hasClaudeMdExternalIncludesApproved")
    fix = f"start `claude` in {ctx.home} once and approve the external import"
    if approved is True:
        return [Result("instructions", GREEN, "external import approved")]
    if approved is False:
        return [Result(
            "instructions", RED,
            "external import NOT approved: sessions run without the engine's rules",
            fix=fix,
        )]  # fmt: skip
    return [Result(
        "instructions", AMBER, "can't verify the external-import approval", fix=fix
    )]  # fmt: skip
