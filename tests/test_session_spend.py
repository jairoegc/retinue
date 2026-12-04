# ----------------------------------------------------------------------------
#  FILE     test_session_spend.py
#  PURPOSE  Prove the spend recorder: deltas, month rollover, the subscription
#           skip, and a registry line that carries provider and model.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     No socket and no real ledger: the client and the ledger path are
#           injected, and every provider is a made-up one.
# ----------------------------------------------------------------------------
"""Tests for bin/session_spend.py."""

import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))

import ledger
import session_spend

NOW = datetime(2026, 11, 11, 15, 0, 0)
ROSTER = {
    "agents": {"planner@acme": {"model": "deepseek/deepseek-flash"}},
    "providers": {
        "deepseek": {
            "prices": {"models": {"deepseek-flash": {"input": 1.0, "output": 2.0}}}
        }
    },
}


def record_row(sid="ses_a", cost=1.5, inp=100, out=50):
    return {
        "id": sid,
        "cost": cost,
        "tokens": {"input": inp, "output": out},
    }


class Client:
    def __init__(self, rows):
        self.rows = rows

    def list_sessions(self):
        return self.rows


def registry(**fields):
    base = {
        "name": "Plan@acme: J2",
        "agent": "planner@acme",
        "org": "acme",
        "provider": "deepseek",
        "model": "deepseek/deepseek-flash",
    }
    base.update(fields)
    return {"ses_a": base}


# --[ pure ]-------------------------------------------------------------------


def test_the_first_reading_records_the_whole_cost():
    delta = session_spend.delta_for(
        {"cost": 1.5, "tokens": {"input": 100, "output": 50}}, None
    )
    assert delta["cost"] == 1.5
    assert delta["tokens"] == {"input": 100, "output": 50}


def test_a_second_reading_records_only_the_difference():
    delta = session_spend.delta_for(
        {"cost": 2.0, "tokens": {"input": 150, "output": 60}},
        {"cost": 1.5, "tokens": {"input": 100, "output": 50}},
    )
    assert delta["cost"] == 0.5
    assert delta["tokens"] == {"input": 50, "output": 10}


def test_an_unchanged_reading_records_nothing():
    same = {"cost": 2.0, "tokens": {"input": 150, "output": 60}}
    assert session_spend.delta_for(same, same) is None


def test_session_totals_reads_cost_and_tokens():
    totals = session_spend.session_totals([record_row()])
    assert totals["ses_a"]["cost"] == 1.5
    assert totals["ses_a"]["tokens"]["output"] == 50


def test_identity_comes_from_the_registry_line():
    who = session_spend.identity_for("ses_a", registry(), ROSTER)
    assert who == {
        "agent": "planner@acme",
        "org": "acme",
        "provider": "deepseek",
        "model": "deepseek/deepseek-flash",
        "priced": False,
    }


def test_a_session_without_a_registry_line_has_no_provider():
    who = session_spend.identity_for("ses_b", {}, ROSTER)
    assert who["provider"] == ""


# --[ a tick ]-----------------------------------------------------------------


def read_ledger(path: Path) -> list:
    # `path` is the monthly folder; every reader reads it the same way.
    return ledger.read_months(path, NOW, NOW, ZoneInfo("UTC"))


def test_a_tick_appends_a_delta_and_updates_the_state(tmp_path):
    path = tmp_path / "ledger"
    state = session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(), state={"month": "", "sessions": {}}, ledger_path=path,
    )  # fmt: skip
    entries = read_ledger(path)
    assert len(entries) == 1
    assert entries[0]["provider"] == "deepseek"
    assert entries[0]["session_id"] == "ses_a"
    assert state["sessions"]["ses_a"]["cost"] == 1.5


def test_a_second_tick_with_no_change_writes_no_line(tmp_path):
    path = tmp_path / "ledger"
    first = session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(), state={"month": "", "sessions": {}}, ledger_path=path,
    )  # fmt: skip
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(), state=first, ledger_path=path,
    )  # fmt: skip
    assert len(read_ledger(path)) == 1


def test_the_subscription_is_skipped_not_zeroed(tmp_path):
    path = tmp_path / "ledger"
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(provider="subscription"), state={"month": "", "sessions": {}},
        ledger_path=path,
    )  # fmt: skip
    assert not path.exists()


def test_a_new_month_starts_from_zero(tmp_path):
    path = tmp_path / "ledger"
    old = {"month": "2026-10", "sessions": {"ses_a": {"cost": 9.0, "tokens": {}}}}
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(), state=old, ledger_path=path,
    )  # fmt: skip
    assert read_ledger(path)[0]["cost_usd"] == 1.5


def test_the_ledger_total_sees_the_delta(tmp_path):
    path = tmp_path / "ledger"
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(), state={"month": "", "sessions": {}}, ledger_path=path,
    )  # fmt: skip
    from zoneinfo import ZoneInfo

    totals = ledger.month_totals(read_ledger(path), NOW, ZoneInfo("UTC"))
    assert totals["deepseek"] == 1.5


def test_state_round_trips(tmp_path):
    path = tmp_path / "state.json"
    session_spend.write_state(path, "2026-11", {"ses_a": {"cost": 1.0}}, "", NOW)
    assert session_spend.read_state(path)["sessions"]["ses_a"]["cost"] == 1.0


def test_the_state_carries_the_last_error_for_the_doctor(tmp_path):
    path = tmp_path / "state.json"
    session_spend.write_state(path, "2026-11", {}, "URLError", NOW)
    assert session_spend.read_state(path)["error"] == "URLError"


def test_a_corrupt_state_file_is_treated_as_empty(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json")
    assert session_spend.read_state(path) == {"month": "", "sessions": {}}


def test_a_session_with_no_provider_is_not_recorded(tmp_path):
    path = tmp_path / "ledger"
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry={}, state={"month": "", "sessions": {}}, ledger_path=path,
    )  # fmt: skip
    assert not path.exists()


def test_a_persona_title_names_no_agent_of_a_hand_opened_session(tmp_path):
    # The title is never read: a persona label stays out of the ledger.
    path = tmp_path / "ledger"
    observed = {"ses_a": {"provider": "deepseek", "model": "deepseek-flash"}}
    row = {**record_row(), "title": "Plan@acme: J2"}
    session_spend.record(
        Client([row]), now=NOW, roster=ROSTER,
        registry={}, observed=observed, state={"month": "", "sessions": {}},
        ledger_path=path,
    )  # fmt: skip
    entry = read_ledger(path)[0]
    assert entry["agent"] is None
    assert entry["unattributed"] is True
    assert "Plan" not in json.dumps(entry)


def test_identity_fills_in_for_a_hand_opened_session(tmp_path):
    path = tmp_path / "ledger"
    observed = {"ses_a": {"provider": "deepseek", "model": "deepseek-flash"}}
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry={}, observed=observed, state={"month": "", "sessions": {}},
        ledger_path=path,
    )  # fmt: skip
    entries = read_ledger(path)
    assert entries[0]["provider"] == "deepseek"
    assert entries[0]["model"] == "deepseek-flash"


def test_the_observation_wins_over_the_summon_line(tmp_path):
    path = tmp_path / "ledger"
    observed = {"ses_a": {"provider": "deepseek", "model": "deepseek-flash"}}
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(provider="subscription", model="claude-agent/sonnet"),
        observed=observed, state={"month": "", "sessions": {}}, ledger_path=path,
    )  # fmt: skip
    assert read_ledger(path)[0]["provider"] == "deepseek"


# --[ 1.2 identity of a hand-opened session ]----------------------------------


def test_a_hand_opened_session_in_an_agents_home_is_booked_to_it(tmp_path):
    home = tmp_path / "acme/planning"
    home.mkdir(parents=True)
    roster = {"agents": {"planner@acme": {"model": "m", "home": str(home)}}}
    who = session_spend.identity_for("ses_b", {}, roster, directory=str(home))
    assert (who["agent"], who["org"]) == ("planner@acme", "acme")


def test_a_plain_folder_is_booked_to_its_org_and_no_agent(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    folder = repo / "acme" / "vision-app"
    folder.mkdir(parents=True)
    monkeypatch.setattr(
        session_spend, "INSTANCE", SimpleNamespace(repo_root=lambda: repo)
    )
    who = session_spend.identity_for("ses_b", {}, ROSTER, directory=str(folder))
    assert (who["agent"], who["org"]) == ("", "acme")


def test_a_folder_outside_the_repo_root_is_booked_to_nobody(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    monkeypatch.setattr(
        session_spend, "INSTANCE", SimpleNamespace(repo_root=lambda: repo)
    )
    who = session_spend.identity_for("ses_b", {}, ROSTER, directory=str(outside))
    assert (who["agent"], who["org"]) == ("", "")


# --[ 3.2 the task a session served ]------------------------------------------


def test_a_mail_opened_session_tags_its_rows_with_the_threads_task(tmp_path):
    path = tmp_path / "ledger"
    asked = []

    def task_of(session_id, mail_thread):
        asked.append((session_id, mail_thread))
        return 7

    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(mail_thread=12), state={"month": "", "sessions": {}},
        ledger_path=path, task_of=task_of,
    )  # fmt: skip
    assert asked == [("ses_a", 12)]
    assert read_ledger(path)[0]["task"] == "task-7"


def test_a_spawned_session_is_asked_by_its_id_alone(tmp_path):
    path = tmp_path / "ledger"
    asked = []
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(), state={"month": "", "sessions": {}},
        ledger_path=path, task_of=lambda s, t: asked.append((s, t)) or 3,
    )  # fmt: skip
    assert asked == [("ses_a", None)]
    assert read_ledger(path)[0]["task"] == "task-3"


def test_an_unresolvable_task_leaves_the_row_untagged(tmp_path):
    path = tmp_path / "ledger"
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(mail_thread=12), state={"month": "", "sessions": {}},
        ledger_path=path, task_of=lambda s, t: None,
    )  # fmt: skip
    assert read_ledger(path)[0]["task"] is None


def test_a_failing_lookup_leaves_the_row_untagged_and_still_records(tmp_path):
    path = tmp_path / "ledger"

    def broken(session_id, mail_thread):
        raise OSError("disk")

    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(mail_thread=12), state={"month": "", "sessions": {}},
        ledger_path=path, task_of=broken,
    )  # fmt: skip
    (entry,) = read_ledger(path)
    assert entry["task"] is None and entry["cost_usd"] == 1.5


def test_without_a_lookup_rows_stay_untagged(tmp_path):
    path = tmp_path / "ledger"
    session_spend.record(
        Client([record_row()]), now=NOW, roster=ROSTER,
        registry=registry(mail_thread=12), state={"month": "", "sessions": {}},
        ledger_path=path,
    )  # fmt: skip
    assert read_ledger(path)[0]["task"] is None


def test_the_tick_reads_tasks_through_the_mailbox_module(monkeypatch, tmp_path):
    # The spend tick never opens the store itself: it asks the mailbox's
    # read-only query.
    import mailbox

    source = Path(session_spend.__file__).read_text()
    assert "sqlite3" not in source
    assert session_spend.task_lookup() is mailbox.session_task
