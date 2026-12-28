# ----------------------------------------------------------------------------
#  FILE     doctor.py
#  PURPOSE  Check that the retinue setup is right, and say how to fix it.
#  PART OF  retinue
# ----------------------------------------------------------------------------
"""Retinue setup check.

Usage: python3 bin/doctor.py [--deep] [--json] [--area AREA ...] [--agent ID]
"""

# Imported names are kept as compatibility re-exports for scripts and tests.
# ruff: noqa: F401

import argparse
import datetime
import getpass
import json
import logging
import mailbox
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from string import Template

import instance
import oc_org_config
import oc_service
import product
import session_spend
from claude_cli import CLAUDE_BIN
from doctor_checks.accounts import check_accounts, login_email
from doctor_checks.agents import check_agents, failure_streaks, role_text_results
from doctor_checks.cast import check_cast
from doctor_checks.core import (
    AMBER,
    GREEN,
    MARK,
    RANK,
    RED,
    Context,
    Result,
    agents,
    read_json,
    state_root,
    worst_status,
)
from doctor_checks.env import check_env
from doctor_checks.flow import check_flow
from doctor_checks.front_end import check_front_end
from doctor_checks.gate import (
    check_gate,
    external_writes_skip_bash,
    hook_files,
    matcher_covers,
)
from doctor_checks.grants import check_grants
from doctor_checks.harness import check_harness
from doctor_checks.instance import (
    check_external_import,
    check_instance,
    check_instructions,
    check_mirrors,
    check_roster_table,
)
from doctor_checks.knowledge import check_knowledge
from doctor_checks.learn import check_learn, retinue_homes, stale_learn_branches
from doctor_checks.logs import check_logs
from doctor_checks.mailbox import check_mailbox
from doctor_checks.manifests import check_manifests
from doctor_checks.memory import check_memory
from doctor_checks.notify import check_notify
from doctor_checks.opencode import _binary_line, check_opencode
from doctor_checks.overrides import check_overrides
from doctor_checks.pets import check_pets, over_cpu_budget
from doctor_checks.phone import check_phone
from doctor_checks.providers import (
    budget_results,
    check_providers,
    model_matrix_results,
    stale_price_results,
)
from doctor_checks.repo_config import check_repo_config
from doctor_checks.schedule import check_devtasks, check_schedule
from doctor_checks.session_box import check_session_box
from doctor_checks.skills import check_skills
from doctor_checks.specs import check_specs, persona_names
from doctor_checks.state import check_state
from doctor_checks.tracker import check_tracker

logger = logging.getLogger("doctor")
USER = getpass.getuser()
ENGINE_HOME = Path(__file__).resolve().parent.parent
CLAUDE_JSON = Path.home() / ".claude.json"
UNIT_DIR = Path.home() / ".config/systemd/user"
DEFAULT_STATE_DIR = product.state_dir()
REQUIRED_PROMPTS = ("delegation-note", "handoff-note", "check", "dev-task")


def command_env(
    base: dict[str, str], uid: int, runtime_root: Path = Path("/run/user")
) -> dict[str, str]:
    """The environment doctor's commands run with.

    A delegated OpenCode run passes only a handful of names, so
    `systemctl --user` there has no XDG_RUNTIME_DIR and reports every unit
    as down. The user's runtime folder is the standard one, so it is filled
    in when missing and present on disk.
    """
    env = dict(base)
    runtime = runtime_root / str(uid)
    if not env.get("XDG_RUNTIME_DIR") and runtime.is_dir():
        env["XDG_RUNTIME_DIR"] = str(runtime)
    return env


def system_run(command: list) -> tuple:
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            env=command_env(dict(os.environ), os.getuid()),
        )
    except FileNotFoundError as exc:
        return 127, str(exc)
    return done.returncode, done.stdout.strip()


def claude_sessions() -> dict:
    code, out = system_run([str(CLAUDE_BIN), "agents", "--json"])
    if code != 0:
        return {}
    return {a["id"]: a for a in json.loads(out or "[]") if a.get("id")}


def make_context(
    pointer: Path | None = None,
    claude_json: Path = CLAUDE_JSON,
    unit_dir: Path = UNIT_DIR,
    run: Callable[[list], tuple] = system_run,
    live_sessions: Callable[[], dict] = claude_sessions,
    engine_home: Path = ENGINE_HOME,
    state_dir: Path | None = None,
) -> Context:
    pointer = pointer or instance.POINTER
    home = loaded = problem = None
    try:
        home = instance.resolve_pointer(pointer)
        loaded = instance.Instance(home)  # uncached: doctor wants the disk now
    except instance.InstanceError as exc:
        problem = str(exc)
    return Context(
        pointer, home, loaded, problem, claude_json, unit_dir, engine_home, run,
        live_sessions, None, state_dir or DEFAULT_STATE_DIR,
    )  # fmt: skip


def today() -> datetime.date:
    return datetime.date.today()


CHECKS = {
    "instance": check_instance,
    "overrides": check_overrides,
    "manifests": check_manifests,
    "instructions": check_instructions,
    "gate": check_gate,
    "harness": check_harness,
    "phone": check_phone,
    "front-end": check_front_end,
    "opencode": check_opencode,
    "schedule": check_schedule,
    "devtasks": check_devtasks,
    "state": check_state,
    "agents": check_agents,
    "logs": check_logs,
    "grants": check_grants,
    "skills": check_skills,
    "learn": check_learn,
    "env": check_env,
    "accounts": check_accounts,
    "providers": check_providers,
    "cast": check_cast,
    "pets": check_pets,
    "mailbox": check_mailbox,
    "notify": check_notify,
    "memory": check_memory,
    "tracker": check_tracker,
    "knowledge": check_knowledge,
    "specs": check_specs,
    "flow": check_flow,
    "repo-config": check_repo_config,
    "session-box": check_session_box,
}


def run_checks(
    ctx: Context,
    areas: list | None = None,
    agent: str | None = None,
    deep: bool = False,
) -> list:
    results = []
    for area, check in CHECKS.items():
        if areas and area not in areas:
            continue
        # Everything but the instance and overrides checks needs a loaded
        # instance; overrides reads instance.json itself.
        if area not in ("instance", "overrides") and ctx.loaded is None:
            continue
        try:
            results += check(ctx)
        except Exception as exc:  # noqa: BLE001 - a broken check must not hide the rest
            results.append(Result(area, RED, f"check crashed: {exc!r}"))
    if deep and ctx.loaded is not None and (not areas or "deep" in areas):
        results += run_deep(ctx, agent)
    if agent:
        results = [r for r in results if r.agent in (agent, None)]
    return results


PROBE_PATH = "~/" + "." + "secrets/doctor-probe"
PROBE_SECONDS = 20
USAGE_LIMIT = re.compile(r"\b(?:spend|usage|session) limit\b")
LIMIT_RESET = re.compile(r"resets [^·\n]+")
PLACEHOLDER = re.compile(r"\$(?:(\w+)|\{(\w+)\})")


def secrets_hook_command(home: Path) -> str | None:
    for name in ("settings.json", "settings.local.json"):
        settings = read_json(home / ".claude" / name, {})
        for groups in settings.get("hooks", {}).values():
            for group in groups:
                for hook in group.get("hooks", []):
                    if "guard_secrets.py" in hook.get("command", ""):
                        return hook["command"]
    return None


def deep_gate(ctx: Context, agent_id: str, home: Path) -> Result:
    command = secrets_hook_command(home)
    if command is None:
        return Result("deep", RED, "secret-path probe: no secrets hook", agent=agent_id)
    event = json.dumps({"tool_name": "Read", "tool_input": {"file_path": PROBE_PATH}})
    try:
        done = subprocess.run(
            ["bash", "-c", command], input=event, capture_output=True, text=True,
            cwd=home, timeout=PROBE_SECONDS, check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return Result("deep", RED, "secret-path probe timed out", agent=agent_id)
    if '"deny"' in done.stdout:
        return Result("deep", GREEN, "secret-path probe denied", agent=agent_id)
    return Result(
        "deep", RED, "secret-path probe was NOT denied: the gate doesn't fire here",
        fix=f"check the secrets hook in {home}/.claude/", agent=agent_id,
    )  # fmt: skip


def deep_prompts(ctx: Context) -> list:
    results = []
    for path in sorted((ctx.home / "prompts").glob("*.txt")):
        text = path.read_text()
        fields = {a or b: "x" for a, b in PLACEHOLDER.findall(text)}
        try:
            Template(text).substitute(fields)
        except (ValueError, KeyError) as exc:
            results.append(Result(
                "deep", RED, f"{path.name} does not render: {exc}",
                fix=f"fix the placeholder in {path} (a literal $ is written $$)",
            ))  # fmt: skip
    return results or [Result("deep", GREEN, "all prompt templates render")]


def deep_units(ctx: Context) -> list:
    # Imported here: they need a working instance, which deep mode has.
    import schedule

    expected = {}
    jobs = read_json(state_root(ctx) / "schedule.json", {}).get("jobs", {})
    if jobs:
        expected[schedule.SERVICE_NAME] = schedule.render_service()
    for job_id, job in jobs.items():
        expected[schedule.timer_name(job_id)] = schedule.render_timer(job_id, job)
    results = []
    for name, text in expected.items():
        path = ctx.unit_dir / name
        if path.exists() and path.read_text() != text:
            results.append(Result(
                "deep", AMBER, f"{name} differs from what the engine renders",
                fix="python3 bin/schedule.py rerender", fix_safe=True,
            ))  # fmt: skip
    return results or [Result("deep", GREEN, "installed units match the engine")]


def deep_pong(ctx: Context, agent_ids: list) -> list:
    if ctx.delegate is None:
        from delegate import delegate as real_delegate

        ctx.delegate = real_delegate

    def ask(agent_id: str) -> Result:
        try:
            answer = ctx.delegate(agent_id, "Reply with the single word PONG.")
        except Exception as exc:  # noqa: BLE001 - any failure is the finding
            if USAGE_LIMIT.search(str(exc)):
                # The plan's quota ran out: nothing in the setup is broken.
                reset = LIMIT_RESET.search(str(exc))
                resets = f", {reset.group(0).strip()}" if reset else ""
                return Result(
                    "deep", AMBER, f"PONG not sent: usage limit reached{resets}",
                    fix="re-run doctor --deep after the reset", agent=agent_id,
                )  # fmt: skip
            return Result("deep", RED, f"PONG failed: {exc}", agent=agent_id)
        body = answer.split("\n", 1)[-1]
        if "PONG" in body.upper():
            return Result("deep", GREEN, "PONG answered", agent=agent_id)
        return Result("deep", RED, f"no PONG: {body[:80]!r}", agent=agent_id)

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(ask, agent_ids))


def run_deep(ctx: Context, agent: str | None) -> list:
    delegable = {
        agent_id: Path(a["home"]).expanduser()
        for agent_id, a in agents(ctx).items()
        if a.get("delegable") and (agent is None or agent_id == agent)
    }
    results = []
    for step in (
        lambda: [deep_gate(ctx, a, h) for a, h in delegable.items() if h.exists()],
        lambda: deep_prompts(ctx),
        lambda: deep_units(ctx),
        lambda: deep_pong(ctx, list(delegable)),
    ):
        try:
            results += step()
        except Exception as exc:  # noqa: BLE001 - a broken step must not hide the rest
            results.append(Result("deep", RED, f"deep step crashed: {exc!r}"))
    return results


def exit_code(results: list) -> int:
    return RANK[worst_status(results)]


def to_json(results: list) -> dict:
    per_agent = {}
    for result in results:
        if result.agent:
            current = per_agent.get(result.agent, GREEN)
            per_agent[result.agent] = max(current, result.status, key=RANK.get)
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "status": worst_status(results),
        "agents": per_agent,
        "results": [asdict(r) for r in results],
    }


def write_health(ctx: Context, data: dict) -> None:
    if ctx.home is None:
        return
    path = state_root(ctx) / "health.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def report_text(results: list) -> str:
    lines = []
    for area in dict.fromkeys(r.area for r in results):
        mine = [r for r in results if r.area == area]
        status = worst_status(mine)
        summary = mine[0].evidence if len(mine) == 1 else f"{len(mine)} checks"
        lines.append(f"{MARK[status]} {area:13} {summary}")
        for result in mine:
            if result.status == GREEN:
                continue
            who = f"[{result.agent}] " if result.agent else ""
            lines.append(f"    {MARK[result.status]} {who}{result.evidence}")
            if result.fix:
                safe = " (safe)" if result.fix_safe else ""
                lines.append(f"      fix{safe}: {result.fix}")
    return "\n".join(lines)


def post_check(areas: list, agent: str | None = None) -> int:
    """Scoped check run by setup scripts after they act; prints problems.

    Returns:
        The doctor exit code for the scoped check (0, 1 or 2).
    """
    ctx = make_context()
    results = run_checks(ctx, areas=areas, agent=agent)
    if worst_status(results) != GREEN:
        sys.stderr.write(report_text(results) + "\n")
    return exit_code(results)


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="doctor.py")
    parser.add_argument("--deep", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--area", action="append", choices=[*CHECKS, "deep"])
    parser.add_argument("--agent")
    args = parser.parse_args(argv)
    ctx = make_context()
    results = run_checks(ctx, areas=args.area, agent=args.agent, deep=args.deep)
    data = to_json(results)
    write_health(ctx, data)
    if ctx.loaded is not None:
        import annotate

        annotate.refresh(ctx.loaded)  # health per agent, for the pets
    out = (
        json.dumps(data, indent=2, ensure_ascii=False)
        if args.json
        else report_text(results)
    )
    sys.stdout.write(out + "\n")
    return exit_code(results)


RED_EXIT = RANK[RED]

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
