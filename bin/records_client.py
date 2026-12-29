# ----------------------------------------------------------------------------
#  FILE     records_client.py
#  PURPOSE  The server client's calls, answered from records and threads.
#  PART OF  retinue
#  CREATED  2026-12-28
# ----------------------------------------------------------------------------
#  WHY      With the front-end managing OpenCode there is no server to ask
#           (est-6). Callers keep their code: same names, same record shape.
#  READ     Used only while `opencode.managed_by` is "front-end".
# ----------------------------------------------------------------------------
"""Stand in for `oc_service.ServerClient` while the front-end runs OpenCode."""

from pathlib import Path

import front_end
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

    def prompts(self, folders: list) -> dict:
        # Waiting cards are only known to the server; say so, don't guess.
        raise ValueError("no server to ask")

    def open_session(
        self,
        title: str,
        directory: Path | str,
        model: str,
        text: str,
        instructions: str | None = None,
    ) -> str:
        return front_end.open_managed(
            self.loaded, Path(directory), title, model, text, instructions
        ).session_id

    def remove_session(self, session_id: str) -> None:
        front_end.close_managed(self.loaded, session_id)
