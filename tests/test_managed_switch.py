# ----------------------------------------------------------------------------
#  FILE     test_managed_switch.py
#  PURPOSE  The switch: off changes nothing, on reads records and opens threads.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import os

import front_end
import instance
import oc_service
import opencode_sessions
import pytest
import records_client
import session_records
import session_spend
import test_session_shell as base

world = base.world
ON = {"front_end": "t3code", "opencode": {"managed_by": "front-end"}}


@pytest.fixture
def loaded(world):
    return session_records.instance.current()


def report(loaded, session, **extra):
    data = {"session": session, "folder": "/r/a", "title": "T", "pid": os.getpid()}
    session_records.write(loaded, {**data, **extra})


def test_the_switch_is_off_unless_it_says_front_end():
    assert not front_end.managed({"front_end": "t3code"})
    assert not front_end.managed({"front_end": "t3code", "opencode": {"bin": "/b"}})
    assert front_end.managed(ON)


def test_the_instance_refuses_the_switch_without_a_front_end():
    with pytest.raises(instance.InstanceError, match="front_end"):
        instance._validate_opencode({"opencode": {"managed_by": "front-end"}})
    instance._validate_opencode(ON)


def test_on_the_server_client_reads_the_records(loaded, monkeypatch):
    monkeypatch.setitem(loaded.data, "front_end", "t3code")
    monkeypatch.setitem(loaded.data, "opencode", {"managed_by": "front-end"})
    monkeypatch.setattr(oc_service.instance, "current", lambda: loaded)

    assert isinstance(oc_service.server_client(), records_client.RecordsClient)


def test_records_look_like_the_servers_sessions(loaded):
    report(loaded, "ses_root", busy=True, cost=1.5, tokens={"input": 3, "output": 4})
    report(loaded, "ses_child", parent="ses_root")
    client = records_client.RecordsClient(loaded)

    listed = client.list_sessions()
    totals = session_spend.session_totals(listed)
    live, error = opencode_sessions.read_live(client, now=0.0)

    assert totals["ses_root"]["cost"] == 1.5
    assert totals["ses_root"]["directory"] == "/r/a"
    assert client.running() == {"ses_root"}
    assert [s.session_id for s in live] == ["ses_root"]
    assert "estimated" in error
