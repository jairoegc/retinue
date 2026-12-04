# ----------------------------------------------------------------------------
#  FILE     ledger.py
#  PURPOSE  Append-only log of OpenCode run spend, and the monthly limit.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      OpenCode runs on metered providers; the roster's
#           monthly_limit_usd needs a record of what was already spent.
#  READ     Pure functions: the caller passes the ledger folder, the roster,
#           the clock and the instance time zone. Only `delegate` and the
#           spend recorder write.
#  GOTCHA   An unpriced model is never free: it is logged with cost None and
#           skipped by the totals, so a limit on such a provider is refused
#           up front (check_budget) rather than silently unenforced.
#  LAYOUT   One file per calendar month in LEDGER_DIR (identity-hygiene D4).
#           The single file from before the rollover is still read, never
#           written, until the one-off migration removes it.
# ----------------------------------------------------------------------------
"""The OpenCode spend ledger: append, read, month totals and the limit."""

import argparse
import json
import logging
import os
import re
import sys
from collections.abc import Collection
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

from opencode_providers import price_of
from provider_policy import SUBSCRIPTION

logger = logging.getLogger(__name__)

LEDGER_DIR = "opencode-ledger"  # a folder of monthly files in the state root
LEDGER_FILE_MODE = 0o600

# --[ 1. files ]--------------------------------------------------------------
#
# Owns the on-disk format: one JSON object per line, one file per month. One
# os.write on an O_APPEND fd keeps concurrent delegations from interleaving a
# line. The delegation log uses the same functions: its rows carry `at`
# (epoch seconds) where a ledger row carries `ts` (ISO 8601).


def legacy_path(base: Path) -> Path:
    """The single file a monthly folder replaced: `<folder>.jsonl`."""
    return base.with_name(base.name + ".jsonl")


def month_path(base: Path, when: datetime) -> Path:
    """The monthly file for a moment, by its calendar month in its own zone."""
    return base / f"{when:%Y-%m}.jsonl"


def row_time(row: dict, tz: tzinfo | None = None) -> datetime | None:
    """When a row happened, in `tz`; None when it carries no readable time."""
    try:
        if "ts" in row:
            when = datetime.fromisoformat(str(row["ts"]))
        elif "at" in row:
            when = datetime.fromtimestamp(float(row["at"]), timezone.utc)
        else:
            return None
        return when.astimezone(tz) if tz is not None else when
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def append(base: Path, row: dict, tz: tzinfo | None = None) -> None:
    """Append one row to the monthly file its own time falls in, created 0600.

    Raises:
        ValueError: the row carries no readable time, so no month holds it.
    """
    when = row_time(row, tz)
    if when is None:
        raise ValueError("a run-log row needs a readable `ts` or `at`")
    base.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(row) + "\n").encode()
    fd = os.open(
        month_path(base, when), os.O_WRONLY | os.O_APPEND | os.O_CREAT, LEDGER_FILE_MODE
    )
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def read(path: Path) -> list[dict]:
    """Return all readable rows of one file; a missing file is empty.

    A corrupt line is skipped with a warning, never raised: one bad line
    must not stop every later run.
    """
    if not path.exists():
        return []
    entries: list[dict] = []
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            parsed = None
        if not isinstance(parsed, dict):
            logger.warning("ledger %s: skipped corrupt line %d", path, number)
            continue
        entries.append(parsed)
    return entries


def read_months(base: Path, first: datetime, last: datetime, tz: tzinfo) -> list[dict]:
    """Rows of every month from `first`'s to `last`'s, in `tz`, plus the legacy file.

    Whole months come back: callers that need one moment filter by time
    themselves (the totals do). The legacy file is read whole while it exists.
    """
    rows: list[dict] = []
    year, month = first.astimezone(tz).year, first.astimezone(tz).month
    end = (last.astimezone(tz).year, last.astimezone(tz).month)
    while (year, month) <= end:
        rows += read(base / f"{year:04d}-{month:02d}.jsonl")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return rows + read(legacy_path(base))


def read_window(base: Path, since: datetime, now: datetime, tz: tzinfo) -> list[dict]:
    """Every row from `since` up to `now`, each counted once, oldest first.

    A row with no readable time is left out: nothing can say whether it is in
    the window. Sorting by time keeps the legacy file's older rows in order.
    """
    found: list[tuple[datetime, dict]] = []
    for row in read_months(base, since, now, tz):
        when = row_time(row, tz)
        if when is not None and since.astimezone(tz) <= when <= now.astimezone(tz):
            found.append((when, row))
    found.sort(key=lambda pair: pair[0])
    return [row for _, row in found]


def recent_window(now: datetime, tz: tzinfo, days: int = 45) -> datetime:
    """Where a reader that wants "this month and the last" starts reading."""
    return (now - timedelta(days=days)).astimezone(tz)


# --[ 2. entry ]---------------------------------------------------------------
#
# Owns the entry's shape. `tier` is recorded even when the roster names none,
# so a later report can cost "smart work this month" without a migration.


def attribute(
    agent: str | None, known: Collection[str] | None
) -> tuple[str | None, bool]:
    """The agent a row may name, and whether the row is unattributed.

    An agent must be a roster id when `known` (the roster's agents) is given.
    Anything else is written unattributed, and the label itself is never
    logged: a persona name stays out of the run logs (casts spec).
    """
    if not agent:
        return None, True
    if known is not None and agent not in known:
        logger.warning("a run-log row named no roster agent; written unattributed")
        return None, True
    return agent, False


# A mailbox task id in any form it was written: `task-N`, `N`, or `t-N`.
TASK_ID = re.compile(r"^\s*(?:task-|t-)?(\d+)\s*$", re.IGNORECASE)
NO_TASK = "no task"


def task_key(task: object) -> str | None:
    """The ledger's form of a task: `task-N` for a mailbox task, else as given.

    Rows written before task ids read `task-N` carry `t-N`; both group as one.
    """
    if task is None or isinstance(task, bool):
        return None
    text = str(task).strip()
    if not text:
        return None
    match = TASK_ID.match(text)
    return f"task-{int(match.group(1))}" if match else text


def make_entry(
    agent: str,
    org: str,
    provider: str,
    model: str,
    session_id: str | None,
    turns: int | None,
    cost_usd: float | None,
    priced: bool,
    now: datetime,
    tier: str | None = None,
    task: str | None = None,
    known: Collection[str] | None = None,
) -> dict:
    """Build one ledger entry; cost_usd is None unless the model is priced.

    Pass the roster's agent ids as `known` in production; see attribute().
    """
    named, unattributed = attribute(agent, known)
    return {
        "ts": now.isoformat(),
        "agent": named,
        "org": org,
        "unattributed": unattributed,
        "provider": provider,
        "model": model,
        "tier": tier,
        "task": task_key(task),
        "session_id": session_id,
        "turns": turns,
        "cost_usd": cost_usd if priced else None,
        "priced": priced,
    }


# --[ 3. totals ]--------------------------------------------------------------


def _in_month(ts: object, now: datetime, tz: tzinfo) -> bool:
    try:
        when = datetime.fromisoformat(str(ts)).astimezone(tz)
    except ValueError:
        return False
    here = now.astimezone(tz)
    return (when.year, when.month) == (here.year, here.month)


def month_totals(entries: list[dict], now: datetime, tz: tzinfo) -> dict[str, float]:
    """Sum priced spend per provider for now's calendar month in tz.

    The subscription never appears: it is unmetered. An unattributed row still
    counts: the monthly limit is about money, not about who spent it.
    """
    totals: dict[str, float] = {}
    for item in entries:
        provider = item.get("provider")
        cost = item.get("cost_usd")
        if provider == SUBSCRIPTION or not item.get("priced"):
            continue
        if not isinstance(cost, (int, float)) or not _in_month(item.get("ts"), now, tz):
            continue
        totals[provider] = totals.get(provider, 0.0) + cost
    return totals


def report_lines(entries: list[dict], now: datetime, tz: tzinfo) -> list[str]:
    """Return printable month lines: one per provider, subscription last."""
    totals = month_totals(entries, now, tz)
    runs: dict[str, int] = {}
    for item in entries:
        provider = item.get("provider")
        if (
            provider in totals
            and item.get("priced")
            and _in_month(item.get("ts"), now, tz)
        ):
            runs[provider] = runs.get(provider, 0) + 1
    # The run count shows a free provider's share, e.g. `local: $0.00 (10 runs)`.
    lines = [
        f"{p}: ${total:.2f} ({runs.get(p, 0)} run{'' if runs.get(p) == 1 else 's'})"
        for p, total in sorted(totals.items())
    ]
    lines.append(f"{SUBSCRIPTION}: unmetered")
    return lines


def task_cost(entries: list[dict], now: datetime, tz: tzinfo) -> dict[str, float]:
    """Sum priced spend per task for now's calendar month in tz.

    Tasks with no priced spend are omitted; the subscription is unmetered
    and never appears.
    """
    totals: dict[str, float] = {}
    for item in entries:
        provider = item.get("provider")
        cost = item.get("cost_usd")
        task = task_key(item.get("task"))
        if provider == SUBSCRIPTION or not task or not item.get("priced"):
            continue
        if not isinstance(cost, (int, float)) or not _in_month(item.get("ts"), now, tz):
            continue
        totals[task] = totals.get(task, 0.0) + cost
    return totals


def _priced_cost(item: dict) -> float:
    cost = item.get("cost_usd")
    if item.get("provider") == SUBSCRIPTION or not item.get("priced"):
        return 0.0
    return float(cost) if isinstance(cost, (int, float)) else 0.0


def task_summary(entries: list[dict], now: datetime, tz: tzinfo) -> dict[str, dict]:
    """Per task for now's month: priced cost, activations, agents, providers.

    An activation is one session (or one row, when it names none): a session's
    spend ticks are one activation. Rows with no task gather under NO_TASK.
    The subscription counts as an activation and a provider, never as cost.
    """
    found: dict[str, dict] = {}
    for index, item in enumerate(entries):
        if not _in_month(item.get("ts"), now, tz):
            continue
        key = task_key(item.get("task")) or NO_TASK
        task = found.setdefault(
            key, {"cost": 0.0, "sessions": set(), "agents": set(), "providers": set()}
        )
        task["cost"] += _priced_cost(item)
        task["sessions"].add(item.get("session_id") or f"row-{index}")
        if item.get("agent"):
            task["agents"].add(str(item["agent"]))
        if item.get("provider"):
            task["providers"].add(str(item["provider"]))
    return found


def task_cost_lines(entries: list[dict], now: datetime, tz: tzinfo) -> list[str]:
    """Printable month lines: one per task, highest cost first, then the spend
    with no task, then the total."""
    summary = task_summary(entries, now, tz)

    def line(key: str, task: dict) -> str:
        count = len(task["sessions"])
        agents = ", ".join(sorted(task["agents"])) or "none"
        providers = ", ".join(sorted(task["providers"])) or "none"
        return (
            f"{key}: ${task['cost']:.2f}, {count} activation{'s' * (count != 1)}, "
            f"agents {agents}, providers {providers}"
        )

    tagged = sorted(
        ((k, v) for k, v in summary.items() if k != NO_TASK),
        key=lambda kv: (-kv[1]["cost"], kv[0]),
    )
    lines = [line(k, v) for k, v in tagged]
    if NO_TASK in summary:
        lines.append(line(NO_TASK, summary[NO_TASK]))
    total = sum(v["cost"] for v in summary.values())
    lines.append(f"total: ${total:.2f}")
    return lines


def month_moment(month: str, tz: tzinfo) -> datetime:
    """A moment inside `month` (YYYY-MM) in tz, for the month readers."""
    try:
        year, number = (int(part) for part in month.split("-"))
        return datetime(year, number, 15, 12, 0, tzinfo=tz)
    except ValueError as exc:
        raise ValueError(f"month must be YYYY-MM, not {month!r}") from exc


# --[ 4. budget ]--------------------------------------------------------------


def check_budget(
    roster: dict,
    entries: list[dict],
    roster_provider: str,
    model: str,
    now: datetime,
    tz: tzinfo,
) -> str | None:
    """Decide whether a run may start.

    Returns:
        None when allowed, else the reason it is refused: the month's
        priced total has reached monthly_limit_usd, or the limit is set but
        the model has no price so spend could not be counted.
    """
    if roster_provider == SUBSCRIPTION:
        return None
    record = (roster.get("providers") or {}).get(roster_provider) or {}
    limit = record.get("monthly_limit_usd")
    if limit is None:
        return None
    if price_of(roster, roster_provider, model) is None:
        return (
            f"{roster_provider} has a monthly limit of ${limit:.2f} but "
            f"{model} has no price: the limit cannot be enforced without one."
        )
    total = month_totals(entries, now, tz).get(roster_provider, 0.0)
    if total >= limit:
        return (
            f"{roster_provider} reached its monthly limit: "
            f"${total:.2f} spent of ${limit:.2f}."
        )
    return None


# --[ 5. command line ]--------------------------------------------------------
#
# Read-only: the operator's view of this month's spend. Writing stays with
# delegate, so there is no `add` command on purpose.


def main(argv: list[str] | None = None) -> int:
    """Print this month's priced spend per provider (`report`) or per task (`task-cost`)."""
    parser = argparse.ArgumentParser(description="OpenCode spend ledger.")
    parser.add_argument("command", choices=("report", "task-cost"))
    parser.add_argument(
        "month", nargs="?", help="YYYY-MM (task-cost); default this month"
    )
    parsed = parser.parse_args(argv)
    command = parsed.command if parsed else None
    # Late import: the pure functions above stay free of the instance.
    from instance import current_or_exit

    loaded = current_or_exit()
    tz = loaded.timezone()
    base = loaded.state_root() / LEDGER_DIR
    now = datetime.now(tz)
    if parsed.month:
        try:
            now = month_moment(parsed.month, tz)
        except ValueError as exc:
            parser.error(str(exc))
    rows = read_months(base, now, now, tz)
    if command == "report":
        lines = report_lines(rows, now, tz)
    else:
        lines = task_cost_lines(rows, now, tz)
    for line in lines:
        sys.stdout.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
