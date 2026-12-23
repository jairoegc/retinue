"""The mailbox's notifications to the operator (self-notify D4, group 5).

The notifier itself is faked by conftest; here only the store's side is
checked: what it hands the notifier, and that it does so after the commit.
"""

from mailbox import Actors, MailboxError, Store

import pytest

ORCH = "chief@personal"


class Clock:
    def __init__(self, start: float = 1_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def mail(tmp_path):
    names = {
        ORCH: ("chief", "personal"),
        "admin@personal": ("admin", "personal"),
        "docs@personal": ("docs", "personal"),
        "planner@acme": ("acme/planner", "acme"),
    }
    dirs = {}
    for agent, (folder, _) in names.items():
        dirs[agent] = tmp_path / "repo" / folder
        dirs[agent].mkdir(parents=True)
    roster = {
        "agents": {
            a: {"home": str(dirs[a]), "org": org} for a, (_, org) in names.items()
        }
    }
    calls = []

    def notifier(*args):
        calls.append(args)

    def make(limits=None, hook=notifier):
        actors = Actors(roster, ORCH, limits) if limits else Actors(roster, ORCH)
        return Store(tmp_path / "mail.sqlite3", actors, Clock(), notifier=hook)

    yield make, dirs, calls


def post(store, dirs, sender, to, kind="question", text="secret words", **kw):
    request = {"directory": str(dirs[sender]), "session": f"s-{sender}"}
    request.update(to=to, kind=kind, text=text, **kw)
    return store.post(request)


def test_a_blocker_to_the_orchestrator_notifies_with_pointers_only(mail):
    make, dirs, calls = mail
    store = make()
    out = post(store, dirs, "planner@acme", ORCH, "blocker")
    assert calls == [("action", "blocker", out["thread"], "planner@acme", "")]
    assert "secret words" not in repr(calls)


def test_an_escalation_is_an_alert(mail):
    make, dirs, calls = mail
    out = post(make(), dirs, "planner@acme", ORCH, "escalation")
    assert calls == [("alert", "escalation", out["thread"], "planner@acme", "")]


def test_mail_between_agents_notifies_nobody(mail):
    make, dirs, calls = mail
    post(make(), dirs, "admin@personal", "docs@personal")
    assert calls == []


def test_a_rolled_back_post_notifies_nobody(mail, monkeypatch):
    make, dirs, calls = mail
    store = make()

    def broken(*args):
        raise MailboxError("boom")

    monkeypatch.setattr(store, "_join", broken)
    with pytest.raises(MailboxError, match="boom"):
        post(store, dirs, "planner@acme", ORCH, "blocker")
    assert calls == []
    # The next transaction starts with an empty outbox.
    monkeypatch.undo()
    post(store, dirs, "admin@personal", "docs@personal")
    assert calls == []


def test_a_thread_out_of_budget_notifies_its_escalation(mail):
    make, dirs, calls = mail
    store = make({"defaults": {"messages": 1}})
    t = post(store, dirs, "admin@personal", "docs@personal")["thread"]
    out = post(store, dirs, "docs@personal", "admin@personal", thread=t)
    assert out["refused"] is True
    assert len(calls) == 1
    level, kind, _, agent, verdict = calls[0]
    assert (level, kind, agent, verdict) == (
        "alert",
        "escalation",
        "engine",
        f"t-{t}-closed",
    )


def test_threads_closed_by_one_tick_share_one_escalation(mail):
    # Spec "Several threads pass their deadline together" (front-end-delivery D3).
    make, dirs, calls = mail
    store = make()
    threads = [
        post(store, dirs, "admin@personal", "docs@personal")["thread"]
        for _ in range(16)
    ]
    store.clock.now += 25 * 3600
    store.pending({})
    assert len(calls) == 1
    level, kind, thread, agent, verdict = calls[0]
    assert (level, kind, agent, verdict) == (
        "alert",
        "escalation",
        "engine",
        "16-threads-closed",
    )
    (text,) = [
        r["text"]
        for r in store.db.execute("SELECT text FROM messages WHERE kind='escalation'")
    ]
    assert all(f"t-{t} " in text for t in threads)
    assert (
        store.db.execute("SELECT about FROM threads WHERE id=?", (thread,)).fetchone()[
            0
        ]
        is None
    )


def test_one_thread_closed_by_a_tick_keeps_its_own_escalation(mail):
    make, dirs, calls = mail
    store = make()
    t = post(store, dirs, "admin@personal", "docs@personal")["thread"]
    store.clock.now += 25 * 3600
    store.pending({})
    assert [c[4] for c in calls] == [f"t-{t}-closed"]


def _gate(tmp_path, store, dirs, drafts, outcomes=()):
    """A fake gate state folder: pending records `{draft: age}` and card log
    outcomes `{draft: outcome}` (front-end-delivery D7)."""
    import json

    gate = tmp_path / "gate"
    (gate / "pending").mkdir(parents=True, exist_ok=True)
    for draft, age in drafts.items():
        record = {"cwd": str(dirs["planner@acme"]), "tool": "Bash",
                  "target": "github", "at": store.clock() - age}  # fmt: skip
        (gate / "pending" / f"{draft}.json").write_text(json.dumps(record))
    with open(gate / "approval-cards.jsonl", "a") as log:
        for draft, outcome in dict(outcomes).items():
            log.write(
                json.dumps({"at": store.clock(), "draft": draft, "outcome": outcome})
                + "\n"
            )
    store.gate_state = gate


def test_an_approval_waiting_two_minutes_notifies_once(tmp_path, mail):
    make, dirs, calls = mail
    store = make()
    _gate(tmp_path, store, dirs, {"ab12": 130})
    store.pending({})
    assert calls == [("action", "approval", "ab12", "planner@acme", "github", "")]
    store.clock.now += 60
    store.pending({})
    assert len(calls) == 1


def test_an_approval_notice_carries_the_session_seen_in_that_folder(tmp_path, mail):
    make, dirs, calls = mail
    store = make()
    store.report_live([{"session": "ses_live", "directory": str(dirs["planner@acme"])}])
    _gate(tmp_path, store, dirs, {"ab12": 130})
    store.pending({})
    assert calls[0][5] == "ses_live"


def test_a_granted_or_declined_approval_never_notifies(tmp_path, mail):
    make, dirs, calls = mail
    store = make()
    _gate(
        tmp_path,
        store,
        dirs,
        {"g1": 300, "d1": 300},
        {"g1": "granted", "d1": "declined"},
    )
    store.pending({})
    assert calls == []


def test_an_approval_under_two_minutes_waits(tmp_path, mail):
    make, dirs, calls = mail
    store = make()
    _gate(tmp_path, store, dirs, {"w1": 60})
    store.pending({})
    assert calls == []
    store.clock.now += 61
    store.pending({})
    assert [c[2] for c in calls] == ["w1"]


def test_no_gate_folder_or_a_bad_record_is_skipped(tmp_path, mail):
    make, dirs, calls = mail
    store = make()
    store.gate_state = tmp_path / "nowhere"
    store.pending({})
    _gate(tmp_path, store, dirs, {})
    (tmp_path / "gate" / "pending" / "bad.json").write_text("{not json")
    store.pending({})
    assert calls == []


def test_a_failing_notifier_never_loses_the_message(mail):
    make, dirs, _ = mail

    def broken(*args):
        raise RuntimeError("channel down")

    store = make(hook=broken)
    out = post(store, dirs, "planner@acme", ORCH, "blocker")
    assert store.show(out["thread"])["log"][0]["text"] == "secret words"


def test_notify_operator_starts_the_notifier_detached(notified):
    import mailbox

    assert mailbox.notify_operator("action", "blocker", 7, "planner@acme") == "started"
    assert notified == [
        {
            "level": "action",
            "kind": "blocker",
            "id": "t-7",
            "agent": "planner@acme",
            "verdict": "",
        }
    ]
    notified.clear()
    mailbox.notify_operator("action", "approval", "ab12", "planner@acme", "github")
    assert notified[0]["id"] == "ab12" and notified[0]["verdict"] == "github"
