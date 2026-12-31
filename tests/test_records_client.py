# ----------------------------------------------------------------------------
#  FILE     test_records_client.py
#  PURPOSE  Records read as sessions; the old switch still loads.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import os

import annotate
import instance
import opencode_sessions
import pytest
import records_client
import session_records
import session_spend
import test_session_shell as base

world = base.world


@pytest.fixture
def loaded(world):
    return session_records.instance.current()


def report(loaded, session, **extra):
    data = {"session": session, "folder": "/r/a", "title": "T", "pid": os.getpid()}
    session_records.write(loaded, {**data, **extra})


@pytest.mark.parametrize("front_end", [None, "none", "t3code"])
def test_an_instance_still_carrying_the_old_switch_loads(front_end):
    data = {"front_end": front_end, "opencode": {"managed_by": "front-end"}}
    instance._validate_opencode(data)


def test_records_look_like_opencode_sessions(loaded):
    report(loaded, "ses_root", busy=True, cost=1.5, tokens={"input": 3, "output": 4})
    report(loaded, "ses_child", parent="ses_root")
    client = records_client.RecordsClient(loaded)

    totals = session_spend.session_totals(client.list_sessions())
    live = opencode_sessions.read_live(client, now=0.0)

    assert totals["ses_root"]["cost"] == 1.5
    assert totals["ses_root"]["directory"] == "/r/a"
    assert client.running() == {"ses_root"}
    assert [(s.session_id, s.state) for s in live] == [("ses_root", "working")]


def test_a_spend_tick_reads_the_records(loaded, tmp_path, monkeypatch):
    # The timer's own entry point: a tick that dies is only a line in the
    # state file, so run it as the unit does.
    report(loaded, "ses_root", cost=1.5)
    state = tmp_path / "spend.json"
    monkeypatch.setattr(session_spend.instance, "current", lambda: loaded)
    monkeypatch.setattr(annotate, "refresh", lambda _loaded: None)
    monkeypatch.setattr(session_spend.ledger, "append", lambda *a, **k: None)

    assert session_spend.main(["--state", str(state)]) == 0

    got = session_spend.read_state(state)
    assert got["sessions"]["ses_root"]["cost"] == 1.5
    assert not got.get("error")
