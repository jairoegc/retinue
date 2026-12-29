# ----------------------------------------------------------------------------
#  FILE     opencode_sessions.py
#  PURPOSE  Read live OpenCode sessions from the operator's server.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      The pulse built the household from `claude agents` and Copilot
#           folders. After the cutover every session lives on the OpenCode
#           server, so without this the overlay is an empty room.
#  READ     A session record carries an id, a title, a folder and times. The
#           state comes from the server's own signals: the running list
#           (`GET /api/session/active`) and the pending permission requests
#           (`GET /api/permission/request`); `time.idle` and `time.viewed`
#           separate an unread reply from a read one. A title may name a
#           roster agent; it is never published.
#  READ     The list route pages: it returns the newest 50 unless a cursor is
#           followed, so `list_sessions` follows it until the server has no
#           more. Archived sessions are left out.
#  GOTCHA   The password is read from the unit's env file, and it must never
#           reach a pet record, a log line or the published JSON.
#  GOTCHA   The client is built once per process and rebuilt only when the
#           unit or its env file changes: a pulse tick reads neither file.
#  GOTCHA   A route this server does not offer is remembered for the life of
#           the process (MISSING_ROUTES), so an older server pays one failed
#           request per route rather than one per tick.
# ----------------------------------------------------------------------------
"""Live OpenCode sessions from the operator's server."""

import base64
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import product

logger = logging.getLogger("opencode_sessions")

SERVER_USERNAME = "opencode"
WORKING_WITHIN_SECONDS = 60.0
ASLEEP_AFTER_SECONDS = 600.0
REQUEST_TIMEOUT_SECONDS = 3.0
# The list returns the newest 50 by default; ask for more and follow the
# cursor, but never follow it forever.
PAGE_LIMIT = 100
MAX_SESSION_PAGES = 20
# One permission call per distinct folder: a cap on a desk with many repos.
MAX_PROMPT_FOLDERS = 20
ROUTE_MISSING_STATUSES = (404, 405, 501)

# Routes this process found missing. Per process, not per tick: an older
# server costs one failed request per route for as long as the pulse runs.
MISSING_ROUTES: set = set()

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
    estimated: bool = False


def state_for(updated: float, now: float) -> str:
    """The fallback state: the age of the session's last change.

    Only used when the server will not say which sessions are running or
    which wait on a permission. Pets from it are marked estimated.
    """
    age = max(0.0, now - updated)
    if age < WORKING_WITHIN_SECONDS:
        return "working"
    if age < ASLEEP_AFTER_SECONDS:
        return "ready"
    return "asleep"


def _seconds(value) -> float:
    """A record's millisecond timestamp in seconds; 0.0 when absent."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value) / 1000.0


def time_of(record: dict, key: str) -> float:
    return _seconds((record.get("time") or {}).get(key))


def updated_seconds(record: dict) -> float:
    return time_of(record, "updated") or time_of(record, "created")


def state_from(record: dict, running, prompts: dict, now: float) -> str:
    """The server's facts to a pet state (design D3).

    `record` is a root session with its subtree folded in; `running` and
    `prompts` are keyed by root session id. A prompt beats running because
    the session is running while it waits for the operator.
    """
    session_id = str(record.get("id") or "")
    if prompts.get(session_id):
        return "need action"
    if session_id in running:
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
    prompts: dict | None = None,
    estimated: bool = False,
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
        state=state_from(record, running, prompts or {}, now),
        since=updated_seconds(record) or now,
        parent_id=str(record.get("parentID") or ""),
        estimated=estimated,
    )


# --[ 2. subagents ]-----------------------------------------------------------
#
# A subagent is a child session: the parent's helper, not another agent, so it
# gets no pet. Its activity counts as its root's, for the times and for both
# server signals.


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


def fold_counts(counts: dict, owner: dict) -> dict:
    folded: dict = {}
    for session_id, count in counts.items():
        root = owner.get(str(session_id), str(session_id))
        folded[root] = folded.get(root, 0) + int(count)
    return folded


# --[ 3. the API ]-------------------------------------------------------------
#
# Read-only routes, basic auth with the server's username and the password the
# caller read from the env file. Nothing logs the header.


class RouteMissing(Exception):
    """The server does not offer a route this module needs."""

    def __init__(self, path: str):
        super().__init__(path)
        self.path = path


def _error_tag(exc: urllib.error.HTTPError) -> str:
    """The `_tag` of the server's error body, or "" when it has none."""
    try:
        body = json.loads(exc.read().decode() or "{}")
    except (ValueError, OSError):
        return ""
    return str(body.get("_tag") or "") if isinstance(body, dict) else ""


class Client:
    def __init__(
        self,
        address: str,
        port: int,
        password: str,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ):
        self.address, self.port, self.timeout = address, port, timeout
        token = base64.b64encode(f"{SERVER_USERNAME}:{password}".encode()).decode()
        self._auth = f"Basic {token}"

    def _get(self, path: str) -> dict | list:
        url = f"http://{self.address}:{self.port}{path}"
        request = urllib.request.Request(url, method="GET")
        request.add_header("Authorization", self._auth)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as answer:
                return json.loads(answer.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            # A folder the server does not know is not a missing route: it
            # simply has no pending request.
            if _error_tag(exc) == "LocationNotFoundError":
                return {"data": []}
            if exc.code in ROUTE_MISSING_STATUSES:
                raise RouteMissing(path) from exc
            raise

    def list_sessions(self) -> list[dict]:
        """Every live session, page by page. Archived sessions are left out."""
        records: list = []
        cursor = ""
        for _ in range(MAX_SESSION_PAGES):
            query = f"archived=false&limit={PAGE_LIMIT}"
            if cursor:
                query += "&cursor=" + urllib.parse.quote(cursor, safe="")
            payload = self._get(f"/api/session?{query}")
            data = payload.get("data") if isinstance(payload, dict) else payload
            if not isinstance(data, list):
                raise TypeError("session list is not a list")
            records.extend(data)
            cursor = ""
            if isinstance(payload, dict):
                cursor = str((payload.get("cursor") or {}).get("next") or "")
            if not cursor or not data:
                break
        return records

    def running(self) -> set:
        """The session ids the server lists as running, subagents included."""
        payload = self._get("/api/session/active")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise TypeError("running sessions are not an object")
        return {str(session_id) for session_id in data}

    def prompts(self, folders) -> dict:
        """Pending permission requests per session id, counted.

        The route is one location's, so it is asked once per folder. Only the
        session id and a count leave here: the request's action, resources,
        metadata and message are dropped with it.
        """
        counts: dict = {}
        wanted = list(dict.fromkeys(str(folder) for folder in folders if folder))
        for folder in wanted[:MAX_PROMPT_FOLDERS]:
            query = urllib.parse.urlencode({"location[directory]": folder})
            payload = self._get(f"/api/permission/request?{query}")
            data = payload.get("data") if isinstance(payload, dict) else None
            if data is None:
                data = []
            if not isinstance(data, list):
                raise TypeError("permission list is not a list")
            for request in data:
                session_id = ""
                if isinstance(request, dict):
                    session_id = str(request.get("sessionID") or "")
                if session_id:
                    counts[session_id] = counts.get(session_id, 0) + 1
        return counts


# --[ 4. one read ]------------------------------------------------------------


def forget_missing_routes() -> None:
    """Forget which routes this process found missing (tests, a new server)."""
    MISSING_ROUTES.clear()


def _signal(name: str, path: str, call, reasons: list):
    """One server signal, or None when the server will not give it."""
    if name in MISSING_ROUTES:
        reasons.append(f"{path} is missing")
        return None
    try:
        return call()
    except RouteMissing:
        MISSING_ROUTES.add(name)
        reasons.append(f"{path} is missing")
    except (urllib.error.URLError, TimeoutError, ValueError, TypeError, OSError) as exc:
        reasons.append(f"{path} refused ({type(exc).__name__})")
    return None


def read_live(client, now: float = 0.0) -> tuple[list, str]:
    """Return (sessions, error). A bad read is a reason, never a raise.

    Without a server signal the state is the age of the last change and the
    sessions say they are estimated; the reason names the route.
    """
    try:
        records = client.list_sessions()
    except RouteMissing as exc:
        return [], f"server route missing: {exc.path}"
    except (urllib.error.URLError, TimeoutError, ValueError, TypeError, OSError) as exc:
        return [], f"server read failed: {type(exc).__name__}"
    roots, owner = root_records(records)
    folders = [(record.get("location") or {}).get("directory") for record in roots]
    reasons: list = []
    running = _signal("active", "/api/session/active", client.running, reasons)
    prompts = _signal(
        "prompts", "/api/permission/request", lambda: client.prompts(folders), reasons
    )
    estimated = bool(reasons)
    sessions = []
    for record in roots:
        session = session_from(
            record,
            now,
            running=fold_ids(running or (), owner),
            prompts=fold_counts(prompts or {}, owner),
            estimated=estimated,
        )
        if session is not None:
            sessions.append(session)
    error = f"estimated state: {'; '.join(reasons)}" if reasons else ""
    return sessions, error


# --[ 5. from the unit ]-------------------------------------------------------
#
# The address and the secret live in the server unit and its env file. A desk
# with no server yields no sessions and no error: that is not a fault.

UNIT_NAME = product.unit("opencode.service")

# The client built from the unit and its env file, kept between ticks: the
# password file is read once, and again only when either file's (mtime, size)
# moves. A one-shot process pays one read, as before.
_client = None
_client_key = None


def _stamp(path) -> tuple | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def forget_client() -> None:
    """Drop the cached client (tests, or a caller that just rewrote the unit)."""
    global _client, _client_key
    _client, _client_key = None, None


def client_from_unit():
    """A client for the operator's server, or None when none is installed.

    The address and the secret are read here and nowhere else; callers get a
    client and never the password. Both files are stat'ed on every call and
    read only when they changed.
    """
    global _client, _client_key
    import oc_service

    managed = oc_service.records_client_if_managed()
    if managed:
        return managed
    unit = oc_service.UNIT_DIR / UNIT_NAME
    env = oc_service.env_file()
    key = (_stamp(unit), _stamp(env))
    if key == _client_key:
        return _client
    if key[0] is None:  # no server unit: not a fault, and nothing to read
        _client, _client_key = None, key
        return None
    address, port = oc_service.parse_unit_address(unit.read_text())
    client = Client(address, port, oc_service.read_password(env))
    # Cached only once built: a failed read is retried, never remembered.
    _client, _client_key = client, key
    return client


def read_from_unit(now: float = 0.0) -> tuple[list, str]:
    try:
        client = client_from_unit()
    except (OSError, ValueError) as exc:
        return [], f"server unreadable: {type(exc).__name__}"
    if client is None:
        return [], ""
    return read_live(client, now=now)
