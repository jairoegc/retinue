# ----------------------------------------------------------------------------
#  FILE     records_client.py
#  PURPOSE  The sessions, in the shape OpenCode's API lists them.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      With the front-end managing OpenCode there is no server to ask
#           (est-6): the plugin's records answer.
# ----------------------------------------------------------------------------
"""Read the session records as OpenCode session objects."""

import session_records

MILLIS = 1000


def as_server_record(record: dict) -> dict:
    updated = int(record.get("updated", 0) * MILLIS)
    busy = bool(record.get("busy"))
    found = {
        "id": record["session"],
        "title": record.get("title", ""),
        "location": {"directory": record.get("folder", "")},
        "time": {
            "created": int(record.get("created") or record.get("updated", 0)) * MILLIS,
            "updated": updated,
            "busy": updated if busy else 0,
            "idle": 0 if busy else updated,
        },
        "tokens": record.get("tokens") or {},
        "cost": record.get("cost") or 0.0,
    }
    if record.get("parent"):
        found["parentID"] = record["parent"]
    if record.get("model"):
        found["model"] = record["model"]
    return found


class RecordsClient:
    def __init__(self, loaded):
        self.loaded = loaded

    def list_sessions(self) -> list:
        return [as_server_record(r) for r in session_records.read_all(self.loaded)]

    def running(self) -> set:
        return {
            r["session"] for r in session_records.read_all(self.loaded) if r["busy"]
        }
