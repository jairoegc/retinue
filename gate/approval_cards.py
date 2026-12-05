# ----------------------------------------------------------------------------
#  FILE     approval_cards.py
#  PURPOSE  Whether the gate may raise approval cards, for the plugin and doctor.
#  PART OF  retinue
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      A card is a second way to say `approve <id>`. It is safe only while
#           no session can answer it: the front-end's store and CLI must be
#           refused (gate-fence-t3). The plugin asks this script once at
#           setup; the doctor imports the same functions.
#  READ     gate-approval-cards design D4, D5. The switch is the policy's
#           `approval_cards` (retinue copies `services.gate.approval_cards`
#           from instance.json), default off.
#  GOTCHA   Fail closed: no policy, a broken one, or any fence gap means
#           `"on": false`, and the plugin keeps today's block.
# ----------------------------------------------------------------------------
"""Approval cards: switch, fence and outcome log.

Usage:
    python3 gate/approval_cards.py status   # JSON for the OpenCode plugin
"""

import json
import sys
import time

from common import APPROVAL_TTL_SECONDS, GATE_STATE_DIR, PENDING_DIR, policy_or_none

# Written by the plugin, one JSON line per answered or withdrawn card:
# {"at", "draft", "outcome"}, plus "kind", "tool", "folder" and "session"
# when the draft's pending record could be read (card-log-type). Never the
# command or its content. Outcomes: granted, declined, expired,
# unavailable (no card could be raised), shared (waited on another's card).
CARDS_LOG = GATE_STATE_DIR / "approval-cards.jsonl"
OUTCOMES = ("granted", "declined", "expired", "unavailable", "shared")


def switch_on(found) -> bool:
    """The policy's switch; only a literal true turns cards on."""
    return found is not None and found.data.get("approval_cards") is True


def fence_gaps() -> list:
    """Front-end stores and CLIs the secrets guard lets through (empty: fenced).

    Probes the guard in-process with one read per store and one run of each
    refused program; nothing touches the real folders.
    """
    from guard_secrets import find_secret, front_end_stores, refused_programs

    found = policy_or_none()
    stores = [
        label
        for label, folder in front_end_stores(found).items()
        if not find_secret(
            {"tool_name": "Read", "tool_input": {"file_path": f"~/{folder}/probe"}}
        )
    ]
    programs = [
        name
        for name in refused_programs(found)
        if not find_secret(
            {"tool_name": "Bash", "tool_input": {"command": f"{name} --version"}}
        )
    ]
    return stores + programs


def status() -> dict:
    switch = switch_on(policy_or_none())
    gaps = fence_gaps()
    return {
        "on": switch and not gaps,
        "switch": switch,
        "fence": not gaps,
        "gaps": gaps,
        "ttl_seconds": APPROVAL_TTL_SECONDS,
        "log": str(CARDS_LOG),
        "pending": str(PENDING_DIR),
    }


def outcomes_since(since: float, path=CARDS_LOG) -> dict:
    """Count of each outcome logged at or after `since` (epoch seconds)."""
    counts = dict.fromkeys(OUTCOMES, 0)
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return counts
    for line in lines:
        try:
            entry = json.loads(line)
            at = float(entry["at"])
            outcome = entry["outcome"]
        except (ValueError, KeyError, TypeError):
            continue
        if at >= since and outcome in counts:
            counts[outcome] += 1
    return counts


def main(argv: list) -> int:
    if argv[1:] != ["status"]:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        result = status()
    except Exception as exc:  # noqa: BLE001 - any failure keeps cards off
        result = {"on": False, "error": str(exc)[:200], "at": time.time()}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
