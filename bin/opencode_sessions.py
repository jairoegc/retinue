# ----------------------------------------------------------------------------
#  FILE     opencode_sessions.py
#  PURPOSE  The live OpenCode sessions, with the state of each.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      The household is built from OpenCode sessions; without this the
#           overlay is an empty room.
#  READ     The plugin's records (session_records.py) carry an id, a title, a
#           folder, times and whether a turn is running. A title may name a
#           roster agent; it is never published.
# ----------------------------------------------------------------------------
"""Live OpenCode sessions, from their records."""

from dataclasses import dataclass
from pathlib import Path

import instance
import records_client

ASLEEP_AFTER_SECONDS = 600.0
TIME_KEYS = ("created", "updated", "busy", "idle", "viewed")

# --[ 1. a session record to a pet ]-------------------------------------------
#
# Pure: record in, session out. An unknown shape yields None rather than a
# made-up pet.


@dataclass(frozen=True)
class OpenCodeSession:
    session_id: str
    title: str
    cwd: Path
    state: str
    since: float
    parent_id: str = ""


def _seconds(value) -> float:
    """A record's millisecond timestamp in seconds; 0.0 when absent."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value) / 1000.0


def time_of(record: dict, key: str) -> float:
    return _seconds((record.get("time") or {}).get(key))


def updated_seconds(record: dict) -> float:
    return time_of(record, "updated") or time_of(record, "created")


def state_from(record: dict, running, now: float) -> str:
    """The records' facts to a pet state (design D3).

    `record` is a root session with its subtree folded in; `running` holds
    root session ids.
    """
    if str(record.get("id") or "") in running:
        return "working"
    idle_at, viewed_at = time_of(record, "idle"), time_of(record, "viewed")
    reference = idle_at or updated_seconds(record) or now
    if max(0.0, now - reference) >= ASLEEP_AFTER_SECONDS:
        return "asleep"
    if not viewed_at or idle_at > viewed_at:
        return "attention"
    return "ready"


def session_from(
    record: dict,
    now: float,
    running=frozenset(),
) -> OpenCodeSession | None:
    session_id = str(record.get("id") or "")
    if not session_id:
        return None
    folder = (record.get("location") or {}).get("directory") or ""
    if not folder:
        return None
    return OpenCodeSession(
        session_id=session_id,
        title=str(record.get("title") or ""),
        cwd=Path(folder),
        state=state_from(record, running, now),
        since=updated_seconds(record) or now,
        parent_id=str(record.get("parentID") or ""),
    )


# --[ 2. subagents ]-----------------------------------------------------------
#
# A subagent is a child session: the parent's helper, not another agent, so it
# gets no pet. Its activity counts as its root's, for the times and for
# whether it is busy.


def _root_id(session_id: str, by_id: dict) -> str | None:
    """The topmost ancestor on the list, or None when the chain leaves it."""
    seen = set()
    current = session_id
    while current in by_id:
        parent = str(by_id[current].get("parentID") or "")
        if not parent:
            return current
        if parent in seen:
            return None
        seen.add(current)
        current = parent
    return None


def root_records(records: list) -> tuple[list[dict], dict]:
    """(root records with their subtree's times merged, id -> root id).

    An orphan, whose parent is not on the list, is dropped: its root is gone,
    so nothing proves it live.
    """
    by_id = {}
    for record in records:
        session_id = str(record.get("id") or "")
        if session_id:
            by_id[session_id] = record
    owner = {session_id: _root_id(session_id, by_id) for session_id in by_id}
    merged: dict = {}
    for session_id, record in by_id.items():
        root = owner[session_id]
        if root is None:
            continue
        times = merged.setdefault(root, {})
        for key in TIME_KEYS:
            value = (record.get("time") or {}).get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            times[key] = max(times.get(key, value), value)
    roots = []
    for session_id, record in by_id.items():
        if owner[session_id] != session_id:
            continue
        folded = dict(record)
        folded["time"] = {**(record.get("time") or {}), **merged.get(session_id, {})}
        roots.append(folded)
    return roots, {sid: root for sid, root in owner.items() if root is not None}


def fold_ids(values, owner: dict) -> set:
    """Session ids folded onto their root: a busy subagent keeps it working."""
    return {owner.get(str(value), str(value)) for value in values}


# --[ 3. one read ]------------------------------------------------------------


def read_live(client, now: float = 0.0) -> list:
    """The root sessions `client` lists, each with its state."""
    roots, owner = root_records(client.list_sessions())
    running = fold_ids(client.running(), owner)
    found = [session_from(record, now, running=running) for record in roots]
    return [session for session in found if session is not None]


def read(now: float = 0.0) -> list:
    return read_live(records_client.RecordsClient(instance.current()), now=now)
