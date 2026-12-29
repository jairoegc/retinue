# ----------------------------------------------------------------------------
#  FILE     brief.py
#  PURPOSE  Run the weekday morning brief: open it, gather it, record it.
#  PART OF  retinue
#  CREATED  2026-10-17
# ----------------------------------------------------------------------------
#  WHY      A headless run can't reach the phone; a session on the OpenCode
#           server can. So the timer opens a session (start), the session
#           calls back here for the deterministic parts (gather, commit),
#           and only ranking and wording are left to the model.
#  READ     Sources, prompts and the budget label come from the
#           instance (brief.json, prompts/). One writer for every brief
#           state file: this script, never the model.
#  GOTCHA   Runs, bookmarks and the ledger are runtime state, under the
#           state root (bin/state_paths.py). The preferences are the
#           operator's configuration: the instance's brief/preferences.md
#           once it exists, else checks/brief/preferences.md under the state
#           root. The roster keeps that key, owned by `operator`, so the gate
#           still refuses an agent writing the old place; the instance copy
#           is configuration like roster.json, kept by the operator in git.
#  GOTCHA   "Confirmed" means composed, not delivered. The session's last
#           action is bin/notify.py (the instance prompt's $notify_ready or
#           $notify_failed); a brief that cannot start is notified by start()
#           itself (self-notify D4).
#  READ     The brief and the check reports open on the OpenCode server
#           (design D10 of delegation-on-opencode).
# ----------------------------------------------------------------------------
"""Weekday morning brief.

Usage:
    python3 bin/brief.py start     # timer entry: open the brief session
    python3 bin/brief.py gather    # called by the session: read the sources
    python3 bin/brief.py commit    # called by the session, JSON on stdin
"""

import json
import logging
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import notify
import state_paths
from delegate import delegate
from runtime import INSTANCE, INSTANCE_HOME, DelegationError
from spawn import (
    checked_opencode_choice,
    defuse_approvals,
    open_opencode_session,
    record,
    session_name,
)

logger = logging.getLogger("brief")

BRIEF_DIR = state_paths.state_path(INSTANCE_HOME, "checks/brief")
# Configuration, not state: the instance's brief/preferences.md once it
# exists, else the old place under the state root (state_paths).
PREFERENCES_PATH = state_paths.preferences_path(INSTANCE_HOME)
BOOKMARKS_PATH = BRIEF_DIR / "bookmarks.json"
LEDGER_PATH = BRIEF_DIR / "ledger.md"
RUNS_PATH = BRIEF_DIR / "runs.json"

TZ = INSTANCE.timezone()
BRIEF = INSTANCE.brief
DEFAULT_SPAN_HOURS = 24
# A session that hasn't committed after this long died; the next run
# redoes the day instead of waiting forever on it.
STALE_GATHERING_HOURS = 2
LEDGER_LOOKBACK_DAYS = 14

WORK_FLAG_CREDITS = 1600  # of 2000: 80 % of the work threshold
PERSONAL_FLAG_CREDITS = 800  # of 1000
UNAVAILABLE_MARKER = "SOURCE UNAVAILABLE:"
# Written by gather, never by an agent: the whole delegation failed.
DELEGATION_FAILED = "ALL SOURCES"
# Which brief sources each agent covers, and the words that name a source
# in a failure line. Unbookmarked sources (a calendar) always read a fixed
# window instead.
AGENT_SOURCES = {agent: tuple(c["sources"]) for agent, c in BRIEF["agents"].items()}
SOURCE_WORDS = {source: tuple(c["words"]) for source, c in BRIEF["sources"].items()}
BOOKMARKED_SOURCES = tuple(s for s, c in BRIEF["sources"].items() if c["bookmarked"])
BUDGET_LABEL = BRIEF["budget_label"]


class BriefError(Exception):
    """A brief step that must not proceed."""


def load_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


# --[ 1. run records ]--------------------------------------------------------
#
# runs.json maps a local date to gathering -> composed | failed. This is the
# only place that decides whether a day still needs a brief.


def day_key(now: datetime) -> str:
    return now.astimezone(TZ).date().isoformat()


def effective_state(record: dict, now: datetime) -> str:
    state = record["state"]
    if state == "gathering":
        age = now - datetime.fromisoformat(record["started_at"])
        if age > timedelta(hours=STALE_GATHERING_HOURS):
            return "failed"
    return state


def should_start(record: dict | None, now: datetime) -> bool:
    return record is None or effective_state(record, now) == "failed"


def previous_weekday(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def missed_line(runs: dict, today: date) -> str | None:
    # No history at all is a first run, not a missed one.
    if not runs:
        return None
    before = previous_weekday(today)
    record = runs.get(before.isoformat())
    if record is not None and record["state"] == "composed":
        return None
    return f"No brief ran on {before:%a %b} {before.day}."


# --[ 2. sources ]------------------------------------------------------------
#
# Turns agent answers into per-source ok/unavailable. A source is only "ok"
# when its agent answered and named no failure for it; anything unsure
# keeps the bookmark where it was.


def span_start(bookmarks: dict, source: str, now: datetime) -> datetime:
    if source in bookmarks:
        return datetime.fromisoformat(bookmarks[source])
    return now - timedelta(hours=DEFAULT_SPAN_HOURS)


def delegation_failure(agent: str, error: str) -> str:
    return f"{UNAVAILABLE_MARKER} {DELEGATION_FAILED} - {agent}: {error}"


def unavailable_sources(agent: str, answer: str) -> set:
    covered = AGENT_SOURCES[agent]
    failed = set()
    for line in answer.splitlines():
        if UNAVAILABLE_MARKER not in line:
            continue
        if DELEGATION_FAILED in line:
            return set(covered)
        named = line.lower()
        hits = {
            source
            for source, words in SOURCE_WORDS.items()
            if source in covered and any(word in named for word in words)
        }
        # "The suite is down" names no source: assume all of them.
        failed |= hits or set(covered)
    return failed


def delegation_cost(answer: str) -> float | None:
    match = re.search(r"cost \$([0-9.]+) est\.", answer)
    return float(match.group(1)) if match else None


def budget_line(budget_text: str) -> str:
    match = re.search(r"work ([0-9.]+)/(\d+), personal ([0-9.]+)/(\d+)", budget_text)
    if match is None:
        return f"{BUDGET_LABEL}: budget unreadable."
    work, work_limit, personal, personal_limit = match.groups()
    flags = []
    if float(work) > WORK_FLAG_CREDITS:
        flags.append(f"work above {WORK_FLAG_CREDITS}")
    if float(personal) > PERSONAL_FLAG_CREDITS:
        flags.append(f"personal above {PERSONAL_FLAG_CREDITS}")
    flag_text = f" FLAG {', '.join(flags)}." if flags else ""
    return (
        f"{BUDGET_LABEL}: work {work}/{work_limit}, personal {personal}/"
        f"{personal_limit}.{flag_text}"
    )


def read_budget() -> str:
    done = subprocess.run(
        INSTANCE.service("swarm")["budget_command"],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout + done.stderr


def recent_ledger(today: date) -> list:
    if not LEDGER_PATH.exists():
        return []
    since = (today - timedelta(days=LEDGER_LOOKBACK_DAYS)).isoformat()
    return [line for line in LEDGER_PATH.read_text().splitlines() if line[:10] >= since]


# --[ 3. prompts ]------------------------------------------------------------
#
# Prompt texts are the instance's; the engine adds the rules every
# source must follow: a fixed failure marker and a fixed empty answer.

FAILURE_RULES = (
    f"If a source is unavailable or a query fails, write exactly "
    f"'{UNAVAILABLE_MARKER} <source> - <error>' and never report a failed "
    "read as nothing. If nothing qualifies, say 'NOTHING TO ACT ON'. "
    "Read-only: no external writes, no drafts."
)


def agent_prompt(agent: str, since: datetime, preferences: str) -> str:
    template = BRIEF["agents"][agent]["prompt"]
    return INSTANCE.prompt(
        template,
        since=f"{since:%Y-%m-%d %H:%M}",
        failure_rules=FAILURE_RULES,
        preferences=preferences,
    )


BRIEF_ID = "morning-brief"  # the brief's job id, and its notification's id


def notify_command(verdict: str, title: str = "") -> str:
    """The brief session's last action: the notifier, at `action` level.

    Relative to the instance folder, where the session runs and `bin` is the
    engine (like `bin/brief.py gather` in the same prompt). The model fills
    the <N> and <weekday> <day> placeholders.
    """
    argv = notify.command_argv(
        "action", kind="brief", id=BRIEF_ID, verdict=verdict,
        agent=INSTANCE.orchestrator["id"], title=title,
    )  # fmt: skip
    return notify.shell_line(["python3", "bin/notify.py", *argv])


# The instance's prompt places them ($notify_ready, $notify_failed); one that
# does not name them still renders.
SESSION_PROMPT = INSTANCE.prompt(
    "brief-session",
    notify_ready=notify_command(
        "<N>-items", "Morning brief <weekday> <day>: <N> items"
    ),
    notify_failed=notify_command("failed"),
)

# The engine notifies for this one (start()): the model only relays the line.
PREFERENCES_MISSING_PROMPT = (
    "Reply with exactly this line and nothing else: 'Morning brief did not "
    "run: brief/preferences.md is missing or "
    "unreadable.'"
)


# --[ 3b. orchestrator sessions ]----------------------------------------------
#
# The brief and a check's report are sessions of the orchestrator the operator
# answers on the phone. On OpenCode they open on the server through spawn's
# OpenCode path, in the instance folder, booked in spawned.json with their
# provider and model so the spend is priced and `spawn.py close` ends them.
# The server's plugin is the gate; there is no per-session tool list.


def orchestrator_record() -> tuple[str, dict]:
    """The orchestrator's roster id and record ({} when the roster lacks it)."""
    agent_id = INSTANCE.orchestrator["id"]
    return agent_id, INSTANCE.roster["agents"].get(agent_id, {})


def server_address() -> str:
    """The installed OpenCode server's URL.

    Raises:
        BriefError: no server is installed.
    """
    import oc_service  # only the server path needs it

    url = oc_service.session_host()
    if url is None:
        raise BriefError("No OpenCode server is installed; the session cannot open.")
    return url


def open_server_session(title: str, message: str) -> str:
    """Open a titled orchestrator session on the server; return its id.

    Raises:
        BriefError: no server, or the provider order, the budget or the
            server refused.
    """
    agent_id, agent = orchestrator_record()
    org = agent.get("org") or agent_id.rpartition("@")[2]
    # The message quotes model output, and a root session's first message
    # reads as the operator's: only the operator approves.
    message = defuse_approvals(message)
    try:
        provider, model = checked_opencode_choice(INSTANCE.roster, agent_id, agent)
        session_id = open_opencode_session(
            agent, agent_id, INSTANCE_HOME, title, message, server_address(),
            model=model,
        )  # fmt: skip
        record(
            session_id, session_name(agent_id, title), str(INSTANCE_HOME),
            provider, model, agent=agent_id, org=org,
        )  # fmt: skip
    except DelegationError as exc:
        raise BriefError(f"{agent_id}: {exc}") from exc
    return session_id


# --[ 4. commands ]-----------------------------------------------------------
#
# start is the timer's entry; gather and commit are called by the session.
# Each loads and saves runs.json itself, so a crash leaves a readable file.


def read_preferences() -> str:
    try:
        return PREFERENCES_PATH.read_text()
    except OSError as exc:
        raise BriefError(f"Preferences unreadable: {exc}") from exc


def start(now: datetime) -> str | None:
    """Open today's brief session unless today is done or in progress.

    Returns:
        The session id, or None when there was nothing to start.
    """
    runs = load_json(RUNS_PATH)
    key = day_key(now)
    if not should_start(runs.get(key), now):
        logger.info("Brief for %s already %s; nothing to do", key, runs[key]["state"])
        return None
    try:
        read_preferences()
        prompt, state = SESSION_PROMPT, "gathering"
    except BriefError as exc:
        logger.error("%s", exc)
        prompt, state = PREFERENCES_MISSING_PROMPT, "failed"
    runs[key] = {"state": state, "started_at": now.isoformat()}
    if state == "failed":
        runs[key]["reason"] = "preferences unreadable"
    save_json(RUNS_PATH, runs)

    local = now.astimezone(TZ)
    title = f"brief {local:%a} {local.day}"
    name = session_name(INSTANCE.orchestrator["id"], title)
    session_id = open_server_session(title, prompt)
    runs = load_json(RUNS_PATH)
    runs[key]["session_id"] = session_id
    if state == "failed":
        # A brief that cannot run is the engine's to report, not the model's.
        outcome = notify.notify(
            "action", kind="brief", id=BRIEF_ID, verdict="failed",
            agent=INSTANCE.orchestrator["id"], session=session_id,
            directory=INSTANCE_HOME,
        )  # fmt: skip
        runs[key]["notified"] = outcome.note
    save_json(RUNS_PATH, runs)
    logger.info("Opened %s (%s)", name, session_id)
    return session_id


def gather(now: datetime) -> str:
    """Read every source for today's brief and return the session's material.

    Raises:
        BriefError: preferences unreadable.
    """
    preferences = read_preferences()
    bookmarks = load_json(BOOKMARKS_PATH)
    prompts = {
        agent: agent_prompt(
            agent,
            span_start(bookmarks, config["span_from"], now).astimezone(TZ),
            preferences,
        )
        for agent, config in BRIEF["agents"].items()
    }

    def ask(agent: str) -> str:
        try:
            return delegate(agent, prompts[agent])
        except DelegationError as exc:
            return delegation_failure(agent, str(exc))

    # Parallel: one agent takes about a minute, and they don't depend on
    # each other.
    with ThreadPoolExecutor(max_workers=len(prompts)) as pool:
        answers = dict(zip(prompts, pool.map(ask, prompts)))
    budget = budget_line(read_budget())

    sources = {}
    for agent, answer in answers.items():
        failed = unavailable_sources(agent, answer)
        sources.update(
            {s: "unavailable" if s in failed else "ok" for s in AGENT_SOURCES[agent]}
        )
    runs = load_json(RUNS_PATH)
    key = day_key(now)
    record = runs.setdefault(key, {"state": "gathering", "started_at": now.isoformat()})
    record.update(
        gather_started=now.isoformat(),
        sources=sources,
        costs={agent: delegation_cost(a) for agent, a in answers.items()},
    )
    save_json(RUNS_PATH, runs)

    today = now.astimezone(TZ).date()
    missed = missed_line({k: v for k, v in runs.items() if k != key}, today)
    unavailable = sorted(s for s, status in sources.items() if status != "ok")
    sections = [f"PREFERENCES\n{preferences}"]
    sections += [f"ANSWER {agent}\n{answer}" for agent, answer in answers.items()]
    sections += [
        f"SOURCES unavailable: {', '.join(unavailable) or 'none'}",
        f"{BUDGET_LABEL.upper()}\n{budget}",
        "LEDGER (last 14 days)\n" + ("\n".join(recent_ledger(today)) or "empty"),
    ]
    if missed:
        sections.append(f"MISSED\n{missed}")
    return "\n\n".join(sections)


def commit(payload: dict, now: datetime) -> None:
    """Record what today's brief reported and move the bookmarks it earned.

    Args:
        payload: {"items": [{source, id, status, line}], "cuts": [str]}.

    Raises:
        BriefError: no gathered run to commit for today.
    """
    runs = load_json(RUNS_PATH)
    key = day_key(now)
    record = runs.get(key)
    if record is None or "gather_started" not in record:
        raise BriefError(f"No gather recorded for {key}; run gather first.")

    lines = [
        f"{key} {item['source']} {item['id']} {item['status']} | {item['line']}\n"
        for item in payload.get("items", [])
    ]
    with LEDGER_PATH.open("a") as ledger:
        ledger.writelines(lines)
    # Bookmarks move to when gathering began, not to now: anything that
    # changed while the agents were reading is picked up tomorrow.
    bookmarks = load_json(BOOKMARKS_PATH)
    for source in BOOKMARKED_SOURCES:
        if record["sources"].get(source) == "ok":
            bookmarks[source] = record["gather_started"]
    save_json(BOOKMARKS_PATH, bookmarks)

    record.update(
        state="composed", composed_at=now.isoformat(), cuts=payload.get("cuts", [])
    )
    save_json(RUNS_PATH, runs)


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    now = datetime.now(TZ)
    try:
        if argv == ["start"]:
            start(now)
        elif argv == ["gather"]:
            sys.stdout.write(gather(now) + "\n")
        elif argv == ["commit"]:
            commit(json.loads(sys.stdin.read()), now)
            logger.info("Brief for %s recorded", day_key(now))
        else:
            logger.error("Usage: brief.py start | gather | commit (JSON on stdin)")
            return 2
    except (BriefError, DelegationError, json.JSONDecodeError) as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
