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

import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import opencode_sessions

NOW = 1_800_000_000.0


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
    def __init__(self, records=None, running=()):
        self.records, self.active = records or [], set(running)

    def list_sessions(self):
        return self.records

    def running(self):
        return set(self.active)


# --[ 1. the state map ]-------------------------------------------------------


def test_a_running_session_is_working_however_old_its_record():
    rec = record(updated_ms=(NOW - 3600) * 1000)
    assert opencode_sessions.state_from(rec, {"ses_a"}, NOW) == "working"


def test_an_idle_session_unseen_since_is_attention():
    rec = record(updated_ms=(NOW - 90) * 1000, idle_ms=(NOW - 90) * 1000,
                 viewed_ms=(NOW - 300) * 1000)  # fmt: skip
    assert opencode_sessions.state_from(rec, set(), NOW) == "attention"


def test_an_idle_session_never_viewed_is_attention():
    rec = record(updated_ms=(NOW - 90) * 1000, idle_ms=(NOW - 90) * 1000)
    assert opencode_sessions.state_from(rec, set(), NOW) == "attention"


def test_an_idle_session_viewed_after_it_went_idle_is_ready():
    rec = record(updated_ms=(NOW - 90) * 1000, idle_ms=(NOW - 90) * 1000,
                 viewed_ms=(NOW - 60) * 1000)  # fmt: skip
    assert opencode_sessions.state_from(rec, set(), NOW) == "ready"


def test_an_idle_session_falls_asleep_after_ten_minutes_even_if_unread():
    rec = record(updated_ms=(NOW - 700) * 1000, idle_ms=(NOW - 700) * 1000,
                 viewed_ms=(NOW - 900) * 1000)  # fmt: skip
    assert opencode_sessions.state_from(rec, set(), NOW) == "asleep"


def test_the_sleep_age_uses_idle_and_falls_back_to_updated():
    # updated moves with bookkeeping; idle is when the session went quiet.
    rec = record(updated_ms=NOW * 1000, idle_ms=(NOW - 700) * 1000)
    assert opencode_sessions.state_from(rec, set(), NOW) == "asleep"


# --[ 2. records ]-------------------------------------------------------------


def test_a_record_becomes_a_session_with_its_folder_and_state():
    session = opencode_sessions.session_from(record(viewed_ms=(NOW - 30) * 1000), NOW)
    assert session.session_id == "ses_a"
    assert session.title == "Plan@acme: J2"
    assert session.cwd == Path("/repo/acme/planning")
    assert session.state == "ready"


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
    sessions = opencode_sessions.read_live(
        FakeClient(records, running={"ses_grandkid"}), NOW
    )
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
    sessions = opencode_sessions.read_live(FakeClient(records), NOW)
    assert sessions[0].state == "attention"  # fresh, unwatched work — not asleep


def test_a_busy_subagent_keeps_its_root_working():
    records = [
        record(sid="ses_root", updated_ms=(NOW - 90) * 1000),
        child("ses_kid", "ses_root", NOW * 1000),
    ]
    sessions = opencode_sessions.read_live(
        FakeClient(records, running={"ses_kid"}), NOW
    )
    assert [s.session_id for s in sessions] == ["ses_root"]
    assert sessions[0].state == "working"


def test_an_orphan_child_is_dropped():
    sessions = opencode_sessions.read_live(
        FakeClient([child("ses_kid", "ses_gone", NOW * 1000)]), NOW
    )
    assert sessions == []
