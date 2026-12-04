import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import brief

NOW = datetime(2026, 10, 19, 4, 0, tzinfo=brief.TZ)  # a Monday


@pytest.fixture
def state(tmp_path, monkeypatch):
    # Brief state in a temp dir, so tests never touch shared-context.
    for name in ("BRIEF_DIR", "BOOKMARKS_PATH", "LEDGER_PATH", "RUNS_PATH"):
        target = (
            tmp_path if name == "BRIEF_DIR" else tmp_path / getattr(brief, name).name
        )
        monkeypatch.setattr(brief, name, target)
    return tmp_path


# --[ run records ]-----------------------------------------------------------


def test_first_run_of_the_day_starts():
    assert brief.should_start(None, NOW)


def test_composed_day_does_not_start_again():
    assert not brief.should_start({"state": "composed"}, NOW)


def test_gathering_in_progress_does_not_start_again():
    record = {"state": "gathering", "started_at": (NOW - timedelta(minutes=5))}
    record["started_at"] = record["started_at"].isoformat()
    assert not brief.should_start(record, NOW)


def test_gathering_older_than_two_hours_counts_as_failed_and_restarts():
    started = (NOW - timedelta(hours=3)).isoformat()
    record = {"state": "gathering", "started_at": started}
    assert brief.effective_state(record, NOW) == "failed"
    assert brief.should_start(record, NOW)


def test_failed_day_starts_again():
    assert brief.should_start({"state": "failed"}, NOW)


# --[ sources ]---------------------------------------------------------------


def test_span_starts_at_the_bookmark():
    bookmarks = {"tickets": "2026-10-16T04:00:00-03:00"}
    assert brief.span_start(bookmarks, "tickets", NOW) == datetime.fromisoformat(
        "2026-10-16T04:00:00-03:00"
    )


def test_span_without_bookmark_starts_24_hours_back():
    assert brief.span_start({}, "mail", NOW) == NOW - timedelta(hours=24)


def test_calendar_marker_marks_only_calendar_unavailable():
    answer = "SOURCE UNAVAILABLE: Google Calendar - missing scope\nMail: ..."
    assert brief.unavailable_sources("admin@personal", answer) == {"calendar"}


def test_unnamed_marker_marks_all_of_that_agents_sources():
    answer = "SOURCE UNAVAILABLE: Microsoft 365 - token expired"
    assert brief.unavailable_sources("admin@personal", answer) == {
        "mail",
        "calendar",
    }


def test_failed_delegation_marks_all_its_sources_whatever_the_error_says():
    answer = brief.delegation_failure("admin@personal", "Gmail token expired")
    assert brief.unavailable_sources("admin@personal", answer) == {
        "mail",
        "calendar",
    }


def test_answer_without_marker_has_no_unavailable_source():
    assert brief.unavailable_sources("planner@acme", "NOTHING TO ACT ON") == set()


def test_cost_is_read_from_the_delegation_header():
    answer = "[planner@acme] session x | turns 10 | cost $0.8512 est.\n..."
    assert brief.delegation_cost(answer) == pytest.approx(0.8512)


# --[ budget line ]-----------------------------------------------------------


def test_budget_line_within_budget_is_not_flagged():
    text = "copilot 2026-10: work 1.4/2000, personal 0.0/1000 (account 4000)"
    assert brief.budget_line(text) == "Credits: work 1.4/2000, personal 0.0/1000."


def test_budget_line_flags_work_above_1600():
    text = "copilot 2026-10: work 1650.0/2000, personal 10.0/1000"
    line = brief.budget_line(text)
    assert "FLAG work above 1600" in line
    assert "personal above" not in line


def test_unparseable_budget_is_reported_not_guessed():
    assert brief.budget_line("Traceback ...") == "Credits: budget unreadable."


# --[ missed runs ]-----------------------------------------------------------


def test_previous_weekday_of_monday_is_friday():
    assert brief.previous_weekday(date(2026, 10, 19)) == date(2026, 10, 16)


def test_missing_previous_weekday_is_reported():
    runs = {"2026-10-15": {"state": "composed"}}
    assert brief.missed_line(runs, date(2026, 10, 19)) == "No brief ran on Fri Oct 16."


def test_failed_previous_weekday_is_reported():
    runs = {"2026-10-16": {"state": "failed"}}
    assert brief.missed_line(runs, date(2026, 10, 19)) == "No brief ran on Fri Oct 16."


def test_composed_previous_weekday_is_not_reported():
    runs = {"2026-10-16": {"state": "composed"}}
    assert brief.missed_line(runs, date(2026, 10, 19)) is None


def test_very_first_run_reports_nothing_missed():
    assert brief.missed_line({}, date(2026, 10, 19)) is None


# --[ commit ]----------------------------------------------------------------


def gathered_record(sources: dict) -> dict:
    return {
        "state": "gathering",
        "started_at": NOW.isoformat(),
        "gather_started": NOW.isoformat(),
        "sources": sources,
    }


def test_commit_moves_bookmarks_only_for_sources_read_ok(state):
    brief.save_json(brief.BOOKMARKS_PATH, {"mail": "2026-10-16T04:00:00-03:00"})
    runs = {"2026-10-19": gathered_record({"tickets": "ok", "mail": "unavailable"})}
    brief.save_json(brief.RUNS_PATH, runs)

    brief.commit({"items": []}, NOW)

    bookmarks = json.loads(brief.BOOKMARKS_PATH.read_text())
    assert bookmarks["tickets"] == NOW.isoformat()
    assert bookmarks["mail"] == "2026-10-16T04:00:00-03:00"


def test_commit_appends_ledger_lines_and_marks_composed(state):
    brief.save_json(brief.RUNS_PATH, {"2026-10-19": gathered_record({"tickets": "ok"})})
    item = {"source": "tickets", "id": "TCK-2155", "status": "overdue", "line": "Pole"}

    brief.commit({"items": [item], "cuts": ["TCK-1: closed"]}, NOW)

    assert (
        brief.LEDGER_PATH.read_text() == "2026-10-19 tickets TCK-2155 overdue | Pole\n"
    )
    record = json.loads(brief.RUNS_PATH.read_text())["2026-10-19"]
    assert record["state"] == "composed"
    assert record["cuts"] == ["TCK-1: closed"]


def test_commit_without_gather_is_refused_and_moves_nothing(state):
    brief.save_json(brief.RUNS_PATH, {})
    with pytest.raises(brief.BriefError, match="gather"):
        brief.commit({"items": []}, NOW)
    assert not brief.BOOKMARKS_PATH.exists()
