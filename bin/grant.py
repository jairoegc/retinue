# ----------------------------------------------------------------------------
#  FILE     grant.py
#  PURPOSE  Add, remove and list the write grants of the operator's agents.
#  PART OF  retinue
#  CREATED  2026-10-21
# ----------------------------------------------------------------------------
#  READ     add and remove are external writes to the gate: each one runs
#           only after the operator's `approve <id>`. list is free. No agent
#           may edit grants.json with a file tool (guard_secrets).
# ----------------------------------------------------------------------------
"""Write grants: where a gated agent may write outside its home.

Usage:
    python3 bin/grant.py add <agent> <path> [--routine <id>]
    python3 bin/grant.py remove <grant-id>
    python3 bin/grant.py list
"""

import logging
import re
import sys
from datetime import datetime
from pathlib import Path

import instance
from grants import GrantError, canonical, load_grants, save_grants

logger = logging.getLogger("grant")


def grant_id(agent_id: str, path: Path, routine: str | None) -> str:
    # admin@agents + .../Purchases -> admin-purchases; readable in `remove`.
    parts = [agent_id.split("@")[0], path.name] + ([routine] if routine else [])
    return re.sub(r"[^a-z0-9]+", "-", "-".join(parts).lower()).strip("-")


def add_grant(
    instance_home: Path,
    roster: dict,
    agent_id: str,
    path: Path,
    routine: str | None,
    today: str,
) -> dict:
    """Record a grant and return it.

    Raises:
        GrantError: unknown agent, missing path, or the grant exists.
    """
    if agent_id not in roster["agents"]:
        raise GrantError(f"Unknown agent {agent_id!r}.")
    resolved = canonical(path)
    if not resolved.is_dir():
        raise GrantError(f"{resolved} does not exist or is not a folder.")
    records = load_grants(instance_home)
    record = {"id": grant_id(agent_id, resolved, routine), "agent": agent_id}
    record["path"] = str(resolved)
    if routine:
        record["routine"] = routine
    record["added"] = today
    if any(other["id"] == record["id"] for other in records):
        raise GrantError(f"Grant {record['id']} already exists.")
    save_grants(instance_home, records + [record])
    return record


def remove_grant(instance_home: Path, record_id: str) -> None:
    records = load_grants(instance_home)
    kept = [record for record in records if record["id"] != record_id]
    if len(kept) == len(records):
        known = ", ".join(record["id"] for record in records) or "none"
        raise GrantError(f"No grant {record_id}. Grants: {known}")
    save_grants(instance_home, kept)


def describe(records: list) -> list:
    lines = []
    for record in records:
        scope = f"routine {record['routine']}" if record.get("routine") else "any"
        lines.append(
            f"{record['id']}  {record['agent']}  {record['path']}  {scope}  "
            f"added {record['added']}"
        )
    return lines


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    loaded = instance.current_or_exit()
    command = argv[0] if argv else ""
    try:
        if command == "list" and len(argv) == 1:
            for line in describe(load_grants(loaded.home)) or ["No grants."]:
                logger.info(line)
            return 0
        if command == "add" and len(argv) in (3, 5):
            routine = None
            if len(argv) == 5:
                if argv[3] != "--routine":
                    raise GrantError(__doc__)
                routine = argv[4]
            today = datetime.now(loaded.timezone()).date().isoformat()
            record = add_grant(
                loaded.home, loaded.roster, argv[1], Path(argv[2]), routine, today
            )
            logger.info("Added %s", describe([record])[0])
            return 0
        if command == "remove" and len(argv) == 2:
            remove_grant(loaded.home, argv[1])
            logger.info("Removed %s", argv[1])
            return 0
    except GrantError as exc:
        logger.error("%s", exc)
        return 1
    logger.error("%s", __doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
