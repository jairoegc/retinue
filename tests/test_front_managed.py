# ----------------------------------------------------------------------------
#  FILE     test_front_managed.py
#  PURPOSE  Open, send and close through the front-end alone.
#  PART OF  retinue
# ----------------------------------------------------------------------------
from pathlib import Path

import front_end
import pytest
import session_records
import test_session_shell as base

world = base.world
SESSION = "ses_managed"


class FrontEnd:
    """Starts a thread and, like the plugin, records the session by its mark."""

    def __init__(self, unhealthy=None, records=True):
        self.unhealthy, self.records, self.texts = unhealthy, records, []

    def health(self):
        return self.unhealthy

    def start(self, cwd, name, model, text):
        self.texts.append(text)
        if self.records:
            session_records.write(
                session_records.instance.current(),
                {
                    "session": SESSION,
                    "folder": str(cwd),
                    "mark": session_records.MARK_RE.search(text)[1],
                },
            )
        return "th-1", None

    def send(self, thread, text):
        self.texts.append((thread, text))


@pytest.fixture
def loaded(world, monkeypatch):
    monkeypatch.setattr(front_end, "STATE_DIR", world / "front")
    monkeypatch.setattr(front_end, "THREADS_FILE", world / "front/threads.json")
    return session_records.instance.current()


def test_open_send_close(loaded):
    front = FrontEnd()

    opened = front_end.open_managed(
        loaded, Path("/r/a"), "n", "m", "do it", "rules", front
    )
    front_end.send_managed(SESSION, "again", front)
    left = front_end.close_managed(loaded, SESSION)

    assert opened.session_id == SESSION
    assert "rules" in front.texts[0] and front.texts[0].endswith("do it")
    assert front.texts[1] == ("th-1", "again")
    assert "th-1" in left and session_records.read_all(loaded) == []


def test_a_stopped_front_end_opens_nothing(loaded):
    front = FrontEnd(unhealthy="stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        front_end.open_managed(loaded, Path("/r/a"), "n", "m", "t", t3=front)

    assert front.texts == []


def test_a_thread_with_no_record_is_reported_by_name(loaded):
    with pytest.raises(RuntimeError, match="th-1"):
        front_end.open_managed(
            loaded,
            Path("/r/a"),
            "n",
            "m",
            "t",
            t3=FrontEnd(records=False),
            wait_seconds=0,
        )


def test_an_unknown_thread_is_not_sent_to(loaded):
    with pytest.raises(RuntimeError, match="no thread"):
        front_end.send_managed("ses_other", "t", FrontEnd())
