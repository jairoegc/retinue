# ----------------------------------------------------------------------------
#  FILE     test_session_records.py
#  PURPOSE  Sessions are known from their records, with OpenCode off.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import os
import subprocess

import pytest
import session_records as records
import test_session_shell as base

world = base.world


def loaded():
    return records.instance.current()


def report(session: str, **extra) -> None:
    data = {"session": session, "folder": "/r/a", "title": "T", "pid": os.getpid()}
    records.write(loaded(), {**data, **extra})


def test_a_mark_finds_its_session_and_outlives_later_reports(world):
    mark = "0123456789abcdef"
    report("ses_one", mark=records.MARK_RE.search(records.mark_line(mark))[1])
    report("ses_one", title="renamed")

    assert records.session_of_mark(loaded(), mark) == "ses_one"
    assert records.read_all(loaded())[0]["title"] == "renamed"


def test_busy_ends_with_the_process_that_said_it(world):
    done = subprocess.Popen(["true"])
    done.wait()
    report("ses_live", busy=True)
    report("ses_dead", busy=True, pid=done.pid)

    busy = {r["session"]: r["busy"] for r in records.read_all(loaded())}

    assert busy == {"ses_live": True, "ses_dead": False}


def test_a_bad_session_id_writes_nothing(world):
    with pytest.raises(ValueError, match="session id"):
        report("../escape")

    assert records.read_all(loaded()) == []
