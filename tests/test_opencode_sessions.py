# ----------------------------------------------------------------------------
#  FILE     test_opencode_sessions.py
#  PURPOSE  Prove the OpenCode source: the state map, subagent folding, paged
#           reads, the estimated fallback and a failed read that is a reason
#           rather than a crash.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     No socket and no unit: the client is injected, and every secret is
#           a sentinel that must not appear in the output.
# ----------------------------------------------------------------------------
"""Tests for bin/opencode_sessions.py."""

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import opencode_sessions

NOW = 1_800_000_000.0
SENTINEL = "unit-test-password"


def record(
    sid="ses_a",
    title="Plan@acme: J2",
    folder="/repo/acme/planning",
    updated_ms=None,
    idle_ms=None,
    viewed_ms=None,
    **extra,
):
    times = {"updated": int(updated_ms if updated_ms is not None else NOW * 1000)}
    if idle_ms is not None:
        times["idle"] = int(idle_ms)
    if viewed_ms is not None:
        times["viewed"] = int(viewed_ms)
    return {
        "id": sid,
        "title": title,
        "location": {"directory": folder},
        "time": times,
        **extra,
    }


class FakeClient:
    """A server with the three read routes, faked."""

    def __init__(self, records=None, raises=None, running=(), prompts=None,
                 pages=None, route_missing=()):  # fmt: skip
        self.records = records or []
        self.raises = raises
        self.active = set(running)
        self.pending = dict(prompts or {})
        self.pages = pages
        self.route_missing = set(route_missing)
        self.calls = []

    def list_sessions(self):
        self.calls.append("session")
        if "session" in self.route_missing:
            raise opencode_sessions.RouteMissing("/api/session")
        if self.raises is not None:
            raise self.raises
        if self.pages is not None:
            return [rec for page in self.pages for rec in page]
        return self.records

    def running(self):
        self.calls.append("active")
        if "active" in self.route_missing:
            raise opencode_sessions.RouteMissing("/api/session/active")
        return set(self.active)

    def prompts(self, folders):
        self.calls.append(("prompts", tuple(folders)))
        if "prompts" in self.route_missing:
            raise opencode_sessions.RouteMissing("/api/permission/request")
        return dict(self.pending)


@pytest.fixture(autouse=True)
def forget_routes():
    opencode_sessions.forget_missing_routes()
    yield
    opencode_sessions.forget_missing_routes()


# --[ 1. the state map ]-------------------------------------------------------


@pytest.mark.parametrize(
    "age,expected",
    [
        (0, "working"),
        (59, "working"),
        (61, "ready"),
        (599, "ready"),
        (601, "asleep"),
    ],
)
def test_the_fallback_state_follows_the_age_of_the_session(age, expected):
    assert opencode_sessions.state_for(NOW - age, NOW) == expected


def test_a_clock_that_ran_backwards_is_not_working_forever():
    assert opencode_sessions.state_for(NOW + 30, NOW) == "working"


def state_of(**record_kwargs) -> str:
    """The state of one record with no server signal."""
    return opencode_sessions.session_from(record(**record_kwargs), NOW).state


def test_a_pending_permission_prompt_is_need_action():
    rec = record()
    assert opencode_sessions.state_from(rec, set(), {"ses_a": 1}, NOW) == "need action"


def test_a_running_session_is_working_however_old_its_record():
    rec = record(updated_ms=(NOW - 3600) * 1000)
    assert opencode_sessions.state_from(rec, {"ses_a"}, {}, NOW) == "working"


def test_a_prompt_beats_running():
    rec = record()
    assert (
        opencode_sessions.state_from(rec, {"ses_a"}, {"ses_a": 1}, NOW) == "need action"
    )


def test_an_idle_session_unseen_since_is_attention():
    rec = record(updated_ms=(NOW - 90) * 1000, idle_ms=(NOW - 90) * 1000,
                 viewed_ms=(NOW - 300) * 1000)  # fmt: skip
    assert opencode_sessions.state_from(rec, set(), {}, NOW) == "attention"


def test_an_idle_session_never_viewed_is_attention():
    rec = record(updated_ms=(NOW - 90) * 1000, idle_ms=(NOW - 90) * 1000)
    assert opencode_sessions.state_from(rec, set(), {}, NOW) == "attention"


def test_an_idle_session_viewed_after_it_went_idle_is_ready():
    rec = record(updated_ms=(NOW - 90) * 1000, idle_ms=(NOW - 90) * 1000,
                 viewed_ms=(NOW - 60) * 1000)  # fmt: skip
    assert opencode_sessions.state_from(rec, set(), {}, NOW) == "ready"


def test_an_idle_session_falls_asleep_after_ten_minutes_even_if_unread():
    rec = record(updated_ms=(NOW - 700) * 1000, idle_ms=(NOW - 700) * 1000,
                 viewed_ms=(NOW - 900) * 1000)  # fmt: skip
    assert opencode_sessions.state_from(rec, set(), {}, NOW) == "asleep"


def test_the_sleep_age_uses_idle_and_falls_back_to_updated():
    # updated moves with bookkeeping; idle is when the session went quiet.
    rec = record(updated_ms=NOW * 1000, idle_ms=(NOW - 700) * 1000)
    assert opencode_sessions.state_from(rec, set(), {}, NOW) == "asleep"


# --[ 2. records ]-------------------------------------------------------------


def test_a_record_becomes_a_session_with_its_folder_and_state():
    session = opencode_sessions.session_from(record(viewed_ms=(NOW - 30) * 1000), NOW)
    assert session.session_id == "ses_a"
    assert session.title == "Plan@acme: J2"
    assert session.cwd == Path("/repo/acme/planning")
    assert session.state == "ready"
    assert session.estimated is False


def test_a_record_without_an_id_or_a_folder_is_skipped():
    assert opencode_sessions.session_from({"title": "x"}, NOW) is None
    assert opencode_sessions.session_from({"id": "ses_a"}, NOW) is None


def test_a_record_without_a_timestamp_is_judged_by_now():
    bare = {"id": "ses_a", "title": "x", "location": {"directory": "/tmp/x"}}
    assert opencode_sessions.session_from(bare, NOW).state == "attention"


def test_an_old_record_is_asleep():
    old = record(updated_ms=(NOW - 3600) * 1000)
    assert opencode_sessions.session_from(old, NOW).state == "asleep"


# --[ 3. subagents ]-----------------------------------------------------------


def child(sid, parent, updated_ms, **times):
    rec = record(sid=sid, title="helper", updated_ms=updated_ms, **times)
    rec["parentID"] = parent
    return rec


def test_a_subagent_is_no_pet_and_its_activity_counts_as_its_roots():
    old = (NOW - 3600) * 1000
    records = [
        record(sid="ses_root", updated_ms=old),
        child("ses_kid", "ses_root", NOW * 1000),
        child("ses_grandkid", "ses_kid", old),
    ]
    sessions, error = opencode_sessions.read_live(
        FakeClient(records, running={"ses_grandkid"}), NOW
    )
    assert error == ""
    assert [s.session_id for s in sessions] == ["ses_root"]
    assert sessions[0].state == "working"
    # An hour-old root is not asleep while its subagent is fresh.
    assert sessions[0].since == NOW


def test_a_subagents_times_fold_into_its_roots():
    old = (NOW - 3600) * 1000
    records = [
        record(sid="ses_root", updated_ms=old),
        child("ses_kid", "ses_root", NOW * 1000),
    ]
    sessions, _ = opencode_sessions.read_live(FakeClient(records), NOW)
    assert sessions[0].state == "attention"  # fresh, unwatched work — not asleep


def test_a_busy_subagent_keeps_its_root_working():
    records = [
        record(sid="ses_root", updated_ms=(NOW - 90) * 1000),
        child("ses_kid", "ses_root", NOW * 1000),
    ]
    sessions, _ = opencode_sessions.read_live(
        FakeClient(records, running={"ses_kid"}), NOW
    )
    assert [s.session_id for s in sessions] == ["ses_root"]
    assert sessions[0].state == "working"


def test_a_subagents_prompt_makes_its_root_need_action():
    records = [
        record(sid="ses_root", updated_ms=(NOW - 90) * 1000),
        child("ses_kid", "ses_root", NOW * 1000),
    ]
    sessions, _ = opencode_sessions.read_live(
        FakeClient(records, prompts={"ses_kid": 1}), NOW
    )
    assert sessions[0].state == "need action"


def test_an_orphan_child_is_dropped():
    sessions, _ = opencode_sessions.read_live(
        FakeClient([child("ses_kid", "ses_gone", NOW * 1000)]), NOW
    )
    assert sessions == []


# --[ 4. reads ]---------------------------------------------------------------


def test_a_good_read_returns_sessions_and_no_error():
    sessions, error = opencode_sessions.read_live(FakeClient([record()]), NOW)
    assert error == ""
    assert [s.session_id for s in sessions] == ["ses_a"]


def test_a_failed_read_returns_a_reason_and_no_sessions():
    client = FakeClient(raises=urllib.error.URLError("down"))
    sessions, error = opencode_sessions.read_live(client, NOW)
    assert sessions == []
    assert "URLError" in error


def test_a_malformed_read_is_a_reason_too():
    sessions, error = opencode_sessions.read_live(
        FakeClient(raises=ValueError("x")), NOW
    )
    assert sessions == [] and error


def test_the_password_never_reaches_a_session_record():
    client = opencode_sessions.Client("127.0.0.1", 4096, SENTINEL)
    sessions, _ = opencode_sessions.read_live(FakeClient([record()]), NOW)
    assert SENTINEL not in repr(sessions)
    assert SENTINEL not in repr(client.__dict__)


# --[ 5. the permission count ]------------------------------------------------


def permission_client(*payloads):
    """A real client whose transport answers with these pending requests."""
    client = opencode_sessions.Client("127.0.0.1", 4096, SENTINEL)

    def fake_get(_path):
        return {
            "location": {"directory": "/repo/acme/planning"},
            "data": list(payloads),
        }

    client._get = fake_get
    return client


def test_only_the_session_id_and_a_count_leave_the_permission_read():
    counts = permission_client(
        {"id": "per_1", "sessionID": "ses_a", "action": "Bash",
         "resources": ["rm -rf /"], "message": "allow?"},
        {"id": "per_2", "sessionID": "ses_a", "action": "Bash"},
        {"id": "per_3", "sessionID": "ses_b", "action": "Edit"},
    ).prompts(["/repo/acme/planning"])  # fmt: skip
    assert counts == {"ses_a": 2, "ses_b": 1}
    assert all(type(value) is int for value in counts.values())


@pytest.mark.parametrize("field", ["action", "resources", "metadata", "message"])
def test_a_permission_request_field_is_dropped(field):
    payload = {
        "id": "per_1",
        "sessionID": "ses_a",
        "action": "Bash",
        field: ["SECRET-VALUE"],
    }
    counts = permission_client(payload).prompts(["/repo/acme/planning"])
    assert "SECRET-VALUE" not in json.dumps(counts)


def test_every_folder_is_asked_for_its_own_pending_requests(monkeypatch):
    asked = []

    def fake_get(self, path):
        asked.append(path)
        return {"data": []}

    monkeypatch.setattr(opencode_sessions.Client, "_get", fake_get)
    client = opencode_sessions.Client("127.0.0.1", 4096, SENTINEL)
    client.prompts(["/repo/acme/planning", "/repo/acme/planning", "/repo/acme/app"])
    assert len(asked) == 2
    assert "location%5Bdirectory%5D=%2Frepo%2Facme%2Fplanning" in asked[0]


def http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("u", code, "error", {}, io.BytesIO(body))


def test_a_folder_the_server_does_not_know_carries_no_prompt(monkeypatch):
    def fake_urlopen(request, timeout=0.0):
        raise http_error(404, b'{"_tag":"LocationNotFoundError","message":"gone"}')

    monkeypatch.setattr(opencode_sessions.urllib.request, "urlopen", fake_urlopen)
    client = opencode_sessions.Client("127.0.0.1", 4096, SENTINEL)
    assert client.prompts(["/gone"]) == {}


def test_a_route_that_is_not_there_is_missing_not_empty(monkeypatch):
    def fake_urlopen(request, timeout=0.0):
        raise http_error(404, b"")

    monkeypatch.setattr(opencode_sessions.urllib.request, "urlopen", fake_urlopen)
    client = opencode_sessions.Client("127.0.0.1", 4096, SENTINEL)
    with pytest.raises(opencode_sessions.RouteMissing):
        client.running()


# --[ 6. paging ]--------------------------------------------------------------


def test_the_client_asks_for_each_page_until_the_cursor_ends(monkeypatch):
    pages = [
        {"data": [record(sid="ses_a")], "cursor": {"next": "c1"}},
        {"data": [record(sid="ses_b")], "cursor": {"next": None}},
    ]
    asked = []

    def fake_get(self, path):
        asked.append(path)
        return pages[len(asked) - 1]

    monkeypatch.setattr(opencode_sessions.Client, "_get", fake_get)
    client = opencode_sessions.Client("127.0.0.1", 4096, "x")
    records = client.list_sessions()
    assert [rec["id"] for rec in records] == ["ses_a", "ses_b"]
    assert len(asked) == 2
    assert "cursor=c1" in asked[1]
    assert "archived=false" in asked[0]


def test_a_read_of_a_paged_list_returns_both_pages():
    sessions, error = opencode_sessions.read_live(
        FakeClient(pages=[[record(sid="ses_a")], [record(sid="ses_b")]]), NOW
    )
    assert error == ""
    assert [s.session_id for s in sessions] == ["ses_a", "ses_b"]


def test_an_empty_page_ends_the_paging(monkeypatch):
    pages = [{"data": [record(sid="ses_a")], "cursor": {"next": "c1"}},
             {"data": [], "cursor": {"next": "c2"}}]  # fmt: skip
    asked = []

    def fake_get(self, path):
        asked.append(path)
        return pages[len(asked) - 1]

    monkeypatch.setattr(opencode_sessions.Client, "_get", fake_get)
    client = opencode_sessions.Client("127.0.0.1", 4096, "x")
    assert [rec["id"] for rec in client.list_sessions()] == ["ses_a"]
    assert len(asked) == 2


def test_paging_stops_at_the_page_cap(monkeypatch):
    asked = []

    def fake_get(self, path):
        asked.append(path)
        return {"data": [record()], "cursor": {"next": "more"}}

    monkeypatch.setattr(opencode_sessions.Client, "_get", fake_get)
    client = opencode_sessions.Client("127.0.0.1", 4096, "x")
    client.list_sessions()
    assert len(asked) == opencode_sessions.MAX_SESSION_PAGES


# --[ 7. the estimated fallback ]-----------------------------------------------


def test_a_missing_active_route_keeps_an_estimated_state_and_names_it():
    client = FakeClient([record(viewed_ms=(NOW - 30) * 1000)], route_missing={"active"})
    sessions, error = opencode_sessions.read_live(client, NOW)
    assert [s.state for s in sessions] == ["ready"]
    assert all(s.estimated for s in sessions)
    assert "/api/session/active" in error


def test_a_missing_prompt_route_is_estimated_too():
    client = FakeClient([record()], route_missing={"prompts"})
    sessions, error = opencode_sessions.read_live(client, NOW)
    assert all(s.estimated for s in sessions)
    assert "/api/permission/request" in error


def test_a_bad_shape_is_the_same_fallback():
    class Bad:
        def list_sessions(self):
            return [record()]

        def running(self):
            raise TypeError("running sessions are not an object")

        def prompts(self, folders):
            return {}

    sessions, error = opencode_sessions.read_live(Bad(), NOW)
    assert sessions and all(s.estimated for s in sessions)
    assert "TypeError" in error


def test_a_missing_route_is_asked_for_once_per_process():
    client = FakeClient([record()], route_missing={"active"})
    opencode_sessions.read_live(client, NOW)
    opencode_sessions.read_live(client, NOW)
    assert client.calls.count("active") == 1


def test_a_working_route_is_asked_every_tick():
    client = FakeClient([record()])
    opencode_sessions.read_live(client, NOW)
    opencode_sessions.read_live(client, NOW)
    assert client.calls.count("active") == 2


def test_a_server_without_the_list_route_is_no_sessions_and_a_reason():
    client = FakeClient([record()], route_missing={"session"})
    sessions, error = opencode_sessions.read_live(client, NOW)
    assert sessions == []
    assert "/api/session" in error


def test_a_route_that_refuses_is_named_but_not_remembered():
    class Refusing(FakeClient):
        def running(self):
            raise urllib.error.URLError("refused")

    sessions, error = opencode_sessions.read_live(Refusing([record()]), NOW)
    assert sessions and all(s.estimated for s in sessions)
    assert "URLError" in error
    assert "active" not in opencode_sessions.MISSING_ROUTES


# --[ 8. from the unit ]-------------------------------------------------------


def test_no_server_unit_means_no_sessions_and_no_error(monkeypatch, tmp_path):
    import oc_service

    monkeypatch.setattr(oc_service, "UNIT_DIR", tmp_path / "units")
    assert opencode_sessions.read_from_unit(NOW) == ([], "")


def test_an_unreadable_server_is_a_reason(monkeypatch, tmp_path):
    import oc_service

    units = tmp_path / "units"
    units.mkdir()
    (units / opencode_sessions.UNIT_NAME).write_text("[Service]\n")
    monkeypatch.setattr(oc_service, "UNIT_DIR", units)
    monkeypatch.setattr(
        oc_service, "parse_unit_address", lambda text: ("127.0.0.1", 4096)
    )

    def missing(_path):
        raise ValueError("no password line")

    monkeypatch.setattr(oc_service, "read_password", missing)
    sessions, error = opencode_sessions.read_from_unit(NOW)
    assert sessions == []
    assert "unreadable" in error


# --[ the client is built once ]-----------------------------------------------


def test_the_password_is_read_once_until_the_unit_or_env_file_changes(
    monkeypatch, tmp_path
):
    import oc_service

    units = tmp_path / "units"
    units.mkdir()
    (units / opencode_sessions.UNIT_NAME).write_text("[Service]\n")
    env = tmp_path / "server.env"
    env.write_text("fixture-line=one\n")
    reads = []

    def read(path):
        reads.append(path)
        return "one"

    monkeypatch.setattr(oc_service, "UNIT_DIR", units)
    monkeypatch.setattr(oc_service, "env_file", lambda *a, **k: env)
    monkeypatch.setattr(
        oc_service, "parse_unit_address", lambda text: ("127.0.0.1", 4096)
    )
    monkeypatch.setattr(oc_service, "read_password", read)
    opencode_sessions.forget_client()
    try:
        first = opencode_sessions.client_from_unit()
        assert opencode_sessions.client_from_unit() is first
        assert len(reads) == 1
        env.write_text("fixture-line=a-longer-one\n")  # the size moved
        second = opencode_sessions.client_from_unit()
        assert second is not first
        assert len(reads) == 2
    finally:
        opencode_sessions.forget_client()


def test_a_failed_password_read_is_retried_not_remembered(monkeypatch, tmp_path):
    import oc_service

    units = tmp_path / "units"
    units.mkdir()
    (units / opencode_sessions.UNIT_NAME).write_text("[Service]\n")
    env = tmp_path / "server.env"
    env.write_text("fixture-line\n")
    attempts = []

    def flaky(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise ValueError("no password line")
        return "pw"

    monkeypatch.setattr(oc_service, "UNIT_DIR", units)
    monkeypatch.setattr(oc_service, "env_file", lambda *a, **k: env)
    monkeypatch.setattr(
        oc_service, "parse_unit_address", lambda text: ("127.0.0.1", 4096)
    )
    monkeypatch.setattr(oc_service, "read_password", flaky)
    opencode_sessions.forget_client()
    try:
        with pytest.raises(ValueError):
            opencode_sessions.client_from_unit()
        assert opencode_sessions.client_from_unit() is not None
        assert len(attempts) == 2
    finally:
        opencode_sessions.forget_client()
