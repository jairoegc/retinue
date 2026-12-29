# ----------------------------------------------------------------------------
#  FILE     test_mail_deliver.py
#  PURPOSE  Host delivery: wake through the thread, lose nothing when it fails.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import mail_deliver
import pytest
import test_mailbox as base

world = base.world
homes = base.homes
SESSION = "s-docs@personal"


class FrontEnd:
    def __init__(self, unhealthy=None, broken=False):
        self.unhealthy, self.broken, self.sent = unhealthy, broken, []

    def health(self):
        return self.unhealthy

    def send(self, thread, text):
        if self.broken:
            raise RuntimeError("gone")
        self.sent.append((thread, text))


@pytest.fixture
def ready(world, monkeypatch):
    store, dirs, clock = world
    record = {
        "session": SESSION,
        "folder": str(dirs["docs@personal"]),
        "updated": clock(),
        "busy": False,
    }
    monkeypatch.setattr(mail_deliver.session_records, "read_all", lambda _: [record])
    monkeypatch.setattr(mail_deliver.front_end, "thread_of", lambda s: "th-1")
    stamp = dirs["docs@personal"] / "delivered"
    monkeypatch.setattr(mail_deliver, "stamp_file", lambda _: stamp)
    base.live(store, dirs, "docs@personal")
    base.mail_session(store, SESSION)
    clock.tick()
    base.post(store, dirs, "admin@personal", "docs@personal")
    return store, record


def tick(store, front, now):
    return mail_deliver.tick(None, store, front, now=now)


def test_a_message_wakes_its_thread_once(ready):
    store, record = ready
    front = FrontEnd()

    first = tick(store, front, record["updated"])
    second = tick(store, front, record["updated"])

    assert len(first["sent"]) == 1 and second["sent"] == []
    assert [thread for thread, _ in front.sent] == ["th-1"]


def test_a_failed_send_is_tried_again(ready):
    store, record = ready

    failed = tick(store, FrontEnd(broken=True), record["updated"])
    again = tick(store, FrontEnd(), record["updated"])

    assert failed["failed"] == again["sent"] != []


def test_a_stopped_front_end_records_nothing(ready):
    store, record = ready

    with pytest.raises(RuntimeError, match="stopped"):
        tick(store, FrontEnd(unhealthy="stopped"), record["updated"])

    assert len(tick(store, FrontEnd(), record["updated"])["sent"]) == 1


def test_a_session_without_a_thread_is_never_woken_from_the_host(ready, monkeypatch):
    store, record = ready
    monkeypatch.setattr(mail_deliver.front_end, "thread_of", lambda s: None)
    monkeypatch.setattr(mail_deliver, "open_thread", lambda *a: (None, "not now"))
    front = FrontEnd()

    done = tick(store, front, record["updated"])

    assert front.sent == [] and done["sent"] == []


def test_with_the_host_delivering_a_plugin_only_shows_counts(ready, monkeypatch):
    store, record = ready
    monkeypatch.setattr(mail_deliver.mailbox, "host_delivers", lambda: True)
    live = mail_deliver.live_sessions(None, record["updated"])

    plugin = mail_deliver.mailbox.handle(store, {"op": "pending", "live": live})

    assert plugin["wakes"] == [] and plugin["opens"] == [] and plugin["entries"]
    assert len(tick(store, FrontEnd(), record["updated"])["sent"]) == 1


def test_the_units_watch_the_store_and_run_one_tick(tmp_path):
    found = mail_deliver.units(tmp_path / "d.py", "x", tmp_path / "mb.sqlite3")

    assert set(found) == {"x-mail.service", "x-mail.timer", "x-mail.path"}
    assert "d.py run" in found["x-mail.service"]
    assert "mb.sqlite3-wal" in found["x-mail.path"]
