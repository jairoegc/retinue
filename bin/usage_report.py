# ----------------------------------------------------------------------------
#  FILE     usage_report.py
#  PURPOSE  Per-agent, per-day runs from the spend ledger, plus current limits.
#  PART OF  retinue
#  CREATED  2026-10-17
# ----------------------------------------------------------------------------
#  WHY      Phase 2 must be justified by measured usage (provider-routing
#           spec). Every OpenCode run writes one ledger entry and every
#           delegation one log row, so the report rebuilds any past day from
#           them: nothing has to run on a schedule.
#  GOTCHA   A ledger entry cannot tell a delegation from a server session;
#           the delegation log's session ids do. A delegation that failed
#           before a run wrote no entry, so the log's errors are counted apart.
# ----------------------------------------------------------------------------
"""Report runs per agent and day, split delegated vs direct.

Usage:
    python3 bin/usage_report.py [days]     # default 14

Subscription runs carry no price, so the dollars shown are the priced
providers' only; the subscription's share is its `/usage` limits.
"""

import logging
import os
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import ledger
import state_paths
from claude_cli import CLAUDE_BIN
from runtime import DELEGATIONS_DIR, INSTANCE, INSTANCE_HOME

logger = logging.getLogger("usage_report")

TZ = INSTANCE.timezone()

DEFAULT_DAYS = 14
LEDGER_PATH = state_paths.state_path(INSTANCE_HOME, ledger.LEDGER_DIR)

# --[ 1. rows ]---------------------------------------------------------------


def local_day(row: dict) -> str | None:
    # Rows carry an aware time; the operator's day is in the instance's zone.
    when = ledger.row_time(row, TZ)
    return when.date().isoformat() if when is not None else None


def aggregate(entries: list, delegations: list) -> dict:
    """Sum runs per (day, agent, kind, provider) from ledger entries.

    Kind is delegated when the entry's session is in the delegation log,
    else direct. Failed delegations count under (day, agent, "failed", "-").
    """
    delegated = {row.get("session_id") for row in delegations if row.get("session_id")}
    totals = defaultdict(lambda: {"runs": 0, "turns": 0, "cost": 0.0})
    for entry in entries:
        day = local_day(entry)
        if day is None:
            continue
        kind = "delegated" if entry.get("session_id") in delegated else "direct"
        agent = entry.get("agent") or "unattributed"
        bucket = totals[(day, agent, kind, entry.get("provider") or "-")]
        bucket["runs"] += 1
        bucket["turns"] += entry.get("turns") or 0
        bucket["cost"] += entry.get("cost_usd") or 0.0
    for row in delegations:
        day = local_day(row)
        if day is None or not row.get("error"):
            continue
        totals[(day, row.get("agent") or "unattributed", "failed", "-")]["runs"] += 1
    return totals


def report_rows(entries: list, delegations: list) -> list:
    rows = []
    for (day, agent, kind, provider), t in sorted(
        aggregate(entries, delegations).items()
    ):
        rows.append(
            f"{day}  {agent:24} {kind:9} {provider:12} {t['runs']:4} runs  "
            f"{t['turns']:5} turns  ${t['cost']:7.2f}"
        )
    return rows


# --[ 2. report ]-------------------------------------------------------------


def current_limits() -> str:
    # One call per login: /usage reports only the account it runs under.
    blocks = []
    for directory in INSTANCE.claude_config_dirs():
        done = subprocess.run(
            [str(CLAUDE_BIN), "-p", "/usage", "--max-turns", "1"],
            capture_output=True,
            text=True,
            check=False,
            cwd=Path.home(),
            env={**os.environ, "CLAUDE_CONFIG_DIR": str(directory)},
        )
        lines = [line for line in done.stdout.splitlines() if "used" in line]
        blocks.append(
            f"{directory.name}:\n" + ("\n".join(lines) or "limits unavailable")
        )
    return "\n".join(blocks)


def task_cost_block(base: Path, now: datetime) -> list:
    """The month's priced spend per task (ledger.py task-cost), with a heading."""
    rows = ledger.read_months(base, now, now, TZ)
    return ["Cost per task this month:", *ledger.task_cost_lines(rows, now, TZ)]


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    days = int(argv[0]) if argv else DEFAULT_DAYS
    now = datetime.now(TZ)
    since = (now - timedelta(days=days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    entries = ledger.read_window(LEDGER_PATH, since, now, TZ)
    delegations = ledger.read_window(DELEGATIONS_DIR, since, now, TZ)
    out = [f"Usage since {since.date().isoformat()} (runs per local day)"]
    out += report_rows(entries, delegations)
    out += ["", *task_cost_block(LEDGER_PATH, now)]
    out += ["", "Subscription limits now:", current_limits()]
    sys.stdout.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
