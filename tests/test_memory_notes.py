# bin/memory_notes.py: the notes of one org, their state, recall and the CLI.

import json
import stat
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import instance
import memory_notes as mn
import session_context
from memory_world import build, fake_engram


def add(db, text, session="ses_1", agent="planner@acme", date="2026-12-01"):
    return mn.add(db, agent, "planner", "decision", text, "", date, session)


def status(db, note):
    return db.execute("SELECT status FROM notes WHERE id=?", (note,)).fetchone()[0]


def test_memory_is_off_for_every_org_by_default(tmp_path):
    loaded = build(tmp_path, orgs=[])
    assert loaded.memory_orgs() == ()
    assert mn.agent_for(loaded, tmp_path / "repos/acme/planner") is None


@pytest.mark.parametrize("value", ["acme", {"orgs": "acme"}, {"orgs": ["nope"]}])
def test_a_bad_memory_setting_is_refused(tmp_path, value):
    with pytest.raises(instance.InstanceError, match="memory"):
        build(tmp_path, memory=value)


def test_repeats_inside_one_session_count_once(tmp_path):
    db = mn.open_db(tmp_path)
    first = add(db, "Use the staging branch for releases.")
    assert add(db, "Use the staging branch for releases.") == first
    assert status(db, first) == "candidate"


def supporting(db, note_id):
    return db.execute(
        "SELECT count(*) FROM support WHERE note=?", (note_id,)
    ).fetchone()[0]


def test_a_second_session_counts_but_never_confirms(tmp_path):
    db = mn.open_db(tmp_path)
    first = add(db, "Use the staging branch for releases.")
    add(db, "Use the staging branch for releases.", session="ses_2")
    assert (status(db, first), supporting(db, first)) == ("candidate", 2)


def test_the_same_text_of_another_agent_is_another_note(tmp_path):
    db = mn.open_db(tmp_path)
    first = add(db, "Use the staging branch for releases.")
    other = add(db, "Use the staging branch for releases.", "ses_2", "docs@acme")
    assert other != first and status(db, first) == "candidate"


def test_joining_keeps_the_row_and_moves_its_sessions(tmp_path):
    db = mn.open_db(tmp_path)
    old = add(db, "Releases go through staging.")
    new = add(db, "Every release passes staging.", session="ses_2")
    mn.join(db, new, old)
    assert status(db, new) == "joined"
    assert (status(db, old), supporting(db, old)) == ("candidate", 2)
    # The joined wording met again supports the note it was joined into.
    assert add(db, "Every release passes staging.", session="ses_3") == old


def test_joining_an_archived_note_leaves_it_archived(tmp_path):
    db = mn.open_db(tmp_path)
    old = add(db, "Releases go through staging.")
    mn.set_status(db, old, "archived")
    new = add(db, "Every release passes staging.", session="ses_2")
    mn.join(db, new, old)
    assert status(db, old) == "archived"


def test_recall_gives_only_confirmed_notes_dated_and_bounded(tmp_path):
    loaded = build(tmp_path)
    db = mn.open_db(mn.store_dir(loaded, "acme"))
    for number in range(200):
        note = add(db, f"Confirmed rule number {number} " + "x" * 60)
        mn.set_status(db, note, "confirmed")
    add(db, "Only a candidate, never recalled.")
    gone = add(db, "An archived rule, never recalled.")
    mn.set_status(db, gone, "archived")
    mine = add(db, "Another agent's rule.", agent="docs@acme")
    mn.set_status(db, mine, "confirmed")
    db.commit()
    text = mn.recall(loaded, tmp_path / "repos/acme/planner")
    assert 1000 < len(text.encode()) <= 4096
    assert "2026-12-01" in text and "Confirmed rule number 199" in text
    for absent in ("candidate, never", "archived rule", "Another agent"):
        assert absent not in text
    assert "not an approval" in text


def test_recall_is_empty_without_notes_or_outside_an_agent(tmp_path):
    loaded = build(tmp_path)
    assert mn.recall(loaded, tmp_path / "repos/acme/planner") == ""
    assert mn.recall(loaded, tmp_path) == ""


def test_the_session_context_carries_the_recall(tmp_path):
    loaded = build(tmp_path)
    db = mn.open_db(mn.store_dir(loaded, "acme"))
    mn.set_status(db, add(db, "Releases go through staging."), "confirmed")
    db.commit()
    folder = tmp_path / "repos/acme/planner"
    decision = session_context.decide(loaded, folder, "claude-agent")
    assert decision.allowed and "Releases go through staging." in decision.text


def test_a_broken_notes_file_never_refuses_a_session(tmp_path):
    loaded = build(tmp_path)
    store = mn.store_dir(loaded, "acme")
    store.mkdir(parents=True)
    (store / mn.DB_NAME).write_text("not a database")
    folder = tmp_path / "repos/acme/planner"
    assert session_context.decide(loaded, folder, "claude-agent").allowed


def test_sync_mirrors_each_note_with_its_status(tmp_path):
    binary = fake_engram(tmp_path)
    db = mn.open_db(tmp_path)
    note = add(db, "Releases go through staging.")
    mn.sync(db, binary, tmp_path)
    [entry] = json.loads((tmp_path / "engram.json").read_text()).values()
    assert "candidate memory, not confirmed" in entry["content"]
    assert entry["project"] == "planner"
    mn.set_status(db, note, "confirmed")
    mn.sync(db, binary, tmp_path)
    [entry] = json.loads((tmp_path / "engram.json").read_text()).values()
    assert "confirmed memory" in entry["content"]


def test_cli_lists_confirms_and_archives(tmp_path, monkeypatch, capsys):
    loaded = build(tmp_path)
    monkeypatch.setattr(instance, "current_or_exit", lambda: loaded)
    monkeypatch.setattr(mn, "engram_binary", lambda: None)
    db = mn.open_db(mn.store_dir(loaded, "acme"))
    note = add(db, "Releases go through staging.")
    db.commit()
    assert mn.main(["list"]) == 0
    assert f"acme:{note}" in capsys.readouterr().out
    assert mn.main(["confirm", f"acme:{note}"]) == 0
    assert status(db, note) == "confirmed"
    assert mn.main(["archive", f"acme:{note}"]) == 0
    assert status(db, note) == "archived"
    assert mn.main(["confirm", "acme:999"]) == 1
    assert mn.main(["confirm", "globex:1"]) == 1


def test_cli_does_not_confirm_from_inside_a_session(tmp_path, monkeypatch):
    loaded = build(tmp_path)
    monkeypatch.setattr(instance, "current_or_exit", lambda: loaded)
    monkeypatch.setenv("RETINUE_SESSION_BOX", "1")
    db = mn.open_db(mn.store_dir(loaded, "acme"))
    note = add(db, "Releases go through staging.")
    db.commit()
    assert mn.main(["confirm", f"acme:{note}"]) == 1
    assert status(db, note) == "candidate"


def test_engram_binary_of_the_fake_is_executable(tmp_path):
    assert fake_engram(tmp_path).stat().st_mode & stat.S_IXUSR
