# ----------------------------------------------------------------------------
#  FILE     annotate.py
#  PURPOSE  Write the pets annotations file: who each agent folder belongs
#           to, how its pet looks, how a delegation is recognised, health.
#  PART OF  retinue
#  CREATED  2026-11-30
# ----------------------------------------------------------------------------
#  WHY      The pets pulse lives in its own repo and imports no retinue code
#           (pets-standalone). Retinue reaches it only through this file: the
#           pulse merges it each tick and shows bare pets without it.
#  READ     The pets repo's `contract/annotations.v1.schema.json`. Labels
#           and looks come from `pet_looks` (roster, cast, manifest persona,
#           role default); health from the doctor's `health.json`; limits
#           from the delegation log.
#  GOTCHA   Best effort everywhere it is called from (doctor, delegate, the
#           spend tick): a failed write is logged, never raised, so the pets
#           can never break retinue. A file past its `ttl` is dropped by the
#           pulse, so the spend tick's rewrite is the heartbeat.
#  GOTCHA   Delegations are recognised by the env marker delegate.py sets,
#           named here; the pulse proves each one live from /proc.
# ----------------------------------------------------------------------------
"""Pets annotations.

Usage:
    python3 bin/annotate.py write    # write the annotations file now
    python3 bin/annotate.py show     # print what would be written
"""

import fcntl
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import product
import state_paths
from pet_looks import label_for, look_for

logger = logging.getLogger("annotate")

CONTRACT = "annotations"
VERSION = 1
TTL_SECONDS = 1800  # the spend tick rewrites every 300 s
LIMIT_WINDOW_SECONDS = 600  # a limit error shows as waiting this long
VISITOR_ROLES = ("gate", "doctor")
DEFAULT_PATH = product.state_dir() / "annotations.json"


# --[ building ]----------------------------------------------------------------


def agent_record(agent_id: str, agent: dict, looks: dict, catalog: dict) -> dict:
    return {
        "folder": str(Path(agent["home"]).expanduser()),
        "role": agent.get("role"),
        "worker": bool(catalog[agent["role"]].devtask),
        "persona": agent.get("persona"),
        "label": label_for(agent, looks, catalog),
        "look": look_for(agent, looks, catalog),
    }


def visitor_records(agents: dict, looks: dict, catalog: dict) -> dict:
    # The first agent holding the role, as the pulse always chose; a role
    # nobody holds is drawn with its role default.
    out = {}
    for role in VISITOR_ROLES:
        holder = next(
            (a for a in agents.values() if a.get("role") == role), {"role": role}
        )
        out[role] = {
            "label": label_for(holder, looks, catalog),
            "look": look_for(holder, looks, catalog),
        }
    return out


def limits_from(rows: list, now: float) -> dict:
    """Agents whose last delegation hit a provider limit, and until when."""
    last: dict = {}
    for entry in rows[-200:]:
        last[entry.get("agent")] = entry
    out = {}
    for agent, entry in last.items():
        error = str(entry.get("error") or "")
        until = entry.get("at", 0) + LIMIT_WINDOW_SECONDS
        if "limit" in error.lower() and until >= now:
            out[agent] = until
    return out


def build(
    agents: dict, looks: dict, catalog: dict, health: dict, limits: dict,
    delegated_env: str, summoner_env: str, now: float, ttl: int = TTL_SECONDS,
    opencode: dict | None = None,
) -> dict:  # fmt: skip
    """One annotations document; pure, so the pets goldens can pin it."""
    doc = {
        "contract": CONTRACT,
        "version": VERSION,
        "written_at": now,
        "ttl": ttl,
        "writer": product.NAME,
        "agents": {
            agent_id: agent_record(agent_id, agent, looks, catalog)
            for agent_id, agent in sorted(agents.items())
            if agent.get("home") and agent.get("role") in catalog
        },
        "visitors": visitor_records(agents, looks, catalog),
        "delegations": {"env": delegated_env, "summoner_env": summoner_env},
        "health": {a: s for a, s in sorted(health.items()) if a in agents},
        "limits": limits,
    }
    if opencode is not None:
        # The OpenCode server's unit and env file, for the pulse to read the
        # household's sessions. Absent when the caller has no server to name.
        doc["opencode"] = opencode
    return doc


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def opencode_location() -> dict:
    """The OpenCode server's unit and env file, as the pets pulse reads it."""
    import oc_service

    return {
        "unit": str(oc_service.UNIT_DIR / oc_service.UNIT_NAME),
        "env_file": str(oc_service.env_file()),
    }


def from_instance(loaded, now: float | None = None) -> dict:
    import ledger
    from pet_looks import cast_looks

    now = time.time() if now is None else now
    shared = state_paths.state_root(loaded.home)
    when = datetime.fromtimestamp(now, timezone.utc)
    rows = ledger.read_window(
        shared / "delegations", when - timedelta(days=45), when, timezone.utc
    )
    agents = loaded.roster.get("agents", {})
    return build(
        agents=agents,
        looks=cast_looks(loaded),
        catalog=loaded.catalog,
        health=_read_json(shared / "health.json", {}).get("agents", {}),
        limits=limits_from(rows, now),
        delegated_env=loaded.service("gate")["delegated_env"],
        summoner_env=product.env("SUMMONER"),
        now=now,
        opencode=opencode_location(),
    )


# --[ writing ]-----------------------------------------------------------------


def write(data: dict, path: Path | None = None) -> Path:
    """Atomic: a reader sees the old file or the new one, never half."""
    path = DEFAULT_PATH if path is None else path
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tmp = path.with_name(f".{path.name}.{os.getpid()}")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    return path


def refresh(loaded=None, path: Path | None = None) -> bool:
    """Rewrite the file from the instance; False (logged) when it failed.

    Callers (doctor, delegate, the spend tick) never fail on the pets.
    """
    try:
        if loaded is None:
            import instance

            loaded = instance.current()
        write(from_instance(loaded), path)
        return True
    except Exception as exc:  # noqa: BLE001 - pets must never break retinue
        logger.warning("annotations not written: %r", exc)
        return False


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    if argv == ["write"]:
        return 0 if refresh() else 1
    if argv == ["show"]:
        import instance

        print(json.dumps(from_instance(instance.current()), indent=1,
                         ensure_ascii=False))  # fmt: skip
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
