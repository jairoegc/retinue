#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     session_spend.py
#  PURPOSE  Record what sessions on the OpenCode server spend, as deltas.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      The ledger saw delegated runs only. A summoned session spends in
#           the UI, so a month's limit was checked against a total that could
#           never grow.
#  READ     Deltas, never totals: the server reports a cumulative cost per
#           session, and a state file keeps the last recorded value so a
#           restart cannot double-count. Provider and model come from the
#           summon's registry line; without one, the model is priced from the
#           roster and reported unpriced if the table has no price.
#  GOTCHA   The subscription is skipped, not zeroed: it is unmetered, and
#           zero-valued entries would bury the paid ones.
# ----------------------------------------------------------------------------
"""Append the sessions' spend to the ledger as deltas.

Usage:
    python3 bin/session_spend.py            # one tick
    python3 bin/session_spend.py install    # write and enable the timer
"""

import argparse
import json
import logging
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import grants
import instance
import ledger
import product
import records_client
import session_identity
import state_paths
import user_units
from opencode_providers import price_of
from provider_policy import SUBSCRIPTION
from runtime import INSTANCE, INSTANCE_HOME

logger = logging.getLogger("session_spend")

STATE_FILE = product.state_dir() / "session-spend.json"
STATE_FIELDS = ("month", "sessions", "checked_at", "error")
LEDGER_PATH = state_paths.state_path(INSTANCE_HOME, ledger.LEDGER_DIR)
SPAWNED_PATH = state_paths.state_path(INSTANCE_HOME, "spawned.json")


# --[ 1. pure parts ]----------------------------------------------------------


def month_of(now: datetime) -> str:
    return now.strftime("%Y-%m")


def session_totals(records: list[dict]) -> dict[str, dict]:
    """Session id -> {cost, tokens, title, directory} from the server's list."""
    found: dict[str, dict] = {}
    for record in records:
        session_id = str(record.get("id") or "")
        if not session_id:
            continue
        tokens = record.get("tokens") or {}
        location = record.get("location") or {}
        found[session_id] = {
            "cost": float(record.get("cost") or 0.0),
            "tokens": tokens if isinstance(tokens, dict) else {},
            "title": str(record.get("title") or ""),
            "directory": str(location.get("directory") or "")
            if isinstance(location, dict)
            else "",
        }
    return found


def delta_for(total: dict, previous: dict | None) -> dict | None:
    """What to record now: the difference since the last reading.

    Returns None when nothing changed, so a quiet tick writes no line.
    """
    cost = float(total.get("cost") or 0.0)
    tokens = total.get("tokens") or {}
    if previous is None:
        previous = {"cost": 0.0, "tokens": {}}
    delta_cost = cost - float(previous.get("cost") or 0.0)
    delta_tokens = {
        key: int(tokens.get(key) or 0)
        - int((previous.get("tokens") or {}).get(key) or 0)
        for key in ("input", "output")
    }
    if delta_cost <= 0 and not any(value > 0 for value in delta_tokens.values()):
        return None
    return {"cost": max(0.0, delta_cost), "tokens": delta_tokens}


def read_state(path: Path = STATE_FILE) -> dict:
    if not path.exists():
        return {"month": "", "sessions": {}}
    try:
        data = json.loads(path.read_text())
    except ValueError:
        logger.warning("%s is unreadable; starting from empty", path)
        return {"month": "", "sessions": {}}
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
        return {"month": "", "sessions": {}}
    return {
        "month": str(data.get("month") or ""),
        "sessions": data["sessions"],
        # Kept for the doctor: it must see a failed tick without the secret.
        "checked_at": str(data.get("checked_at") or ""),
        "error": str(data.get("error") or ""),
    }


def write_state(
    path: Path, month: str, sessions: dict, error: str, now: datetime
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "month": month,
        "sessions": sessions,
        "checked_at": now.isoformat(),
        "error": error,
    }, indent=2) + "\n")  # fmt: skip


# --[ 2. provider and model for a session ]------------------------------------


def read_registry(path: Path = SPAWNED_PATH) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except ValueError:
        return {}


def identity_from_folder(directory: str, roster: dict) -> tuple[str, str]:
    """(roster agent, org) for a session's folder; both empty when unknown.

    The agent is the roster agent whose home holds the folder (longest match,
    as grants.agent_for_dir picks it). Without one, the org is the folder's
    first level under the repo root, and the agent is empty.
    """
    if not directory:
        return "", ""
    path = Path(directory)
    homed = {
        agent_id: agent
        for agent_id, agent in (roster.get("agents") or {}).items()
        if agent.get("home")
    }
    agent = grants.agent_for_dir(path, {"agents": homed}) or ""
    if agent:
        return agent, agent.rpartition("@")[2]
    root = INSTANCE.repo_root().resolve()
    resolved = path.resolve()
    if root in resolved.parents:
        return "", resolved.relative_to(root).parts[0]
    return "", ""


def identity_for(
    session_id: str,
    registry: dict,
    roster: dict,
    observed: dict | None = None,
    directory: str = "",
) -> dict:  # fmt: skip
    """Provider, model, agent and org for one session.

    The summon line records what was asked for; the gate's observation records
    what actually ran. The observation wins when they disagree, because the
    money follows the model that answered.

    Who the session belongs to is never read from a title (run-logs spec): a
    registry line that carries `agent` decides; otherwise the session's folder.
    """
    entry = registry.get(session_id) or {}
    provider = entry.get("provider") or ""
    model = entry.get("model") or ""
    seen = (observed or {}).get(session_id) or {}
    if seen.get("provider") and seen.get("model"):
        if provider and (provider != seen["provider"] or model != seen["model"]):
            logger.warning(
                "%s was summoned on %s/%s but runs on %s/%s",
                session_id, provider, model, seen["provider"], seen["model"],
            )  # fmt: skip
        provider, model = seen["provider"], seen["model"]
    if "agent" in entry:
        agent = str(entry.get("agent") or "")
        org = str(entry.get("org") or "") or agent.rpartition("@")[2]
    else:
        agent, org = identity_from_folder(
            str(entry.get("cwd") or "") or directory, roster
        )
    if not provider:
        return {
            "agent": agent,
            "org": org,
            "provider": "",
            "model": "",
            "priced": False,
        }
    if not model and agent:
        model = ((roster.get("agents") or {}).get(agent) or {}).get("model") or ""
    return {
        "agent": agent,
        "org": org,
        "provider": provider,
        "model": model,
        "priced": False,
    }


# --[ 3. one tick ]------------------------------------------------------------


def task_lookup() -> Callable[[str, int | None], int | None]:
    """The mailbox's read-only query for the task a session serves.

    Imported late: the pure parts above never touch the mailbox, and this
    module never opens its store.
    """
    import mailbox

    return mailbox.session_task


def served_task(task_of, session_id: str, entry: dict) -> str | None:
    """`task-N` for the session, or None when unknown or the lookup fails."""
    if task_of is None:
        return None
    mail_thread = entry.get("mail_thread")
    try:
        found = task_of(
            session_id, int(mail_thread) if mail_thread is not None else None
        )
    except Exception as exc:  # noqa: BLE001 - a lookup must never lose spend
        logger.warning("task of %s unknown: %r", session_id, exc)
        return None
    return ledger.task_key(found) if found else None


def record(client, *, now: datetime, roster: dict, registry: dict, state: dict,
           observed: dict | None = None,
           ledger_path: Path = LEDGER_PATH,
           task_of: Callable[[str, int | None], int | None] | None = None,
           ) -> dict:  # fmt: skip
    """Append deltas for every session and return the new state.

    `task_of(session, mail_thread)` names the task a session served (run-logs
    spec); without it, or when it names none, rows stay untagged.
    """
    records = client.list_sessions()
    totals = session_totals(records)
    month = month_of(now)
    sessions = {} if state.get("month") != month else dict(state.get("sessions") or {})
    for session_id, total in totals.items():
        delta = delta_for(total, sessions.get(session_id))
        sessions[session_id] = {
            "cost": total["cost"],
            "tokens": total["tokens"],
            "title": total.get("title", ""),
        }
        if delta is None:
            continue
        who = identity_for(
            session_id, registry, roster, observed, total.get("directory", "")
        )  # fmt: skip
        if who["provider"] == SUBSCRIPTION:
            continue
        if not who["provider"] or not who["model"]:
            # A session opened by hand has no summon line, and the list
            # carries no model: attributing it to a provider would be a guess.
            logger.info("no provider for %s; not recorded", session_id)
            continue
        priced = bool(price_of(roster, who["provider"], who["model"]))
        task = served_task(task_of, session_id, registry.get(session_id) or {})
        # Spend nobody can attribute is still counted (unattributed row).
        ledger.append(ledger_path, ledger.make_entry(
            agent=who["agent"], org=who["org"], provider=who["provider"],
            model=who["model"], session_id=session_id, turns=None,
            cost_usd=delta["cost"] if priced or delta["cost"] > 0 else None,
            priced=priced or delta["cost"] > 0, now=now, task=task,
            known=roster.get("agents") or {},
        ))  # fmt: skip
    return {"month": month, "sessions": sessions}


# --[ 4. the timer ]-----------------------------------------------------------

SERVICE_UNIT = product.unit("spend.service")
TIMER_UNIT = product.unit("spend.timer")
TICK_SECONDS = 300


def units(python: str, script: Path) -> dict:
    """The user units by file name."""
    return {
        SERVICE_UNIT: (
            "[Unit]\nDescription=Record OpenCode session spend in the ledger\n\n"
            f"[Service]\nType=oneshot\nExecStart={python} {script}\n"
        ),
        TIMER_UNIT: (
            "[Unit]\n"
            f"Description=Record OpenCode session spend every {TICK_SECONDS}s\n\n"
            f"[Timer]\nOnUnitActiveSec={TICK_SECONDS}\nOnBootSec=120\n"
            "AccuracySec=30s\n\n[Install]\nWantedBy=timers.target\n"
        ),
    }


def install(unit_dir: Path = user_units.UNIT_DIR, run=None) -> dict:
    # The units name the installed engine, so adopting never re-renders them.
    script = instance.engine_dir(instance.current().home) / "bin" / "session_spend.py"
    return user_units.install(
        units(sys.executable, script), [TIMER_UNIT], unit_dir, run
    )


# --[ 5. main ]----------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=("install",))
    parser.add_argument("--state", type=Path, default=STATE_FILE)
    args = parser.parse_args(argv)

    if args.action == "install":
        print(json.dumps(install(), indent=2))
        return 0
    now = datetime.now(instance.current().timezone())
    state = read_state(args.state)
    # The pets annotations' heartbeat: rewritten every tick, so a file past
    # its ttl means retinue stopped (annotate.py). Never fails the tick.
    import annotate

    annotate.refresh(instance.current())
    try:
        new = record(
            records_client.RecordsClient(instance.current()),
            now=now,
            roster=instance.current().roster,
            registry=read_registry(),
            observed=session_identity.read(),
            state=state,
            task_of=task_lookup(),
        )
        write_state(args.state, new["month"], new["sessions"], "", now)
        return 0
    except Exception as exc:  # noqa: BLE001 - a timer must record, not die
        logger.error("spend tick failed: %r", exc)
        write_state(
            args.state, state["month"], state["sessions"], type(exc).__name__, now
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
