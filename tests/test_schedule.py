import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import schedule

TODAY = date(2026, 10, 19)
UTC = timezone.utc


def runs_every(hours: float, count: int = 7) -> list:
    start = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
    return [start + timedelta(hours=hours * i) for i in range(count)]


def check(**overrides) -> dict:
    job = {
        "kind": "check",
        "calendar": "Mon..Fri 09:00 Europe/Lisbon",
        "title": "TCK-123 to QA",
        "task": "Tell me when TCK-123 reaches QA.",
        "until": "2026-10-23",
    }
    return job | overrides


# --[ validation ]------------------------------------------------------------


def test_valid_check_passes():
    schedule.validate_check("tck-123-qa", check(), {}, runs_every(24), TODAY)


@pytest.mark.parametrize("job_id", ["TCK-123", "-lead", "a b", "x" * 41, ""])
def test_bad_ids_are_refused(job_id):
    with pytest.raises(schedule.ScheduleError, match="id"):
        schedule.validate_check(job_id, check(), {}, runs_every(24), TODAY)


def test_existing_id_is_refused():
    with pytest.raises(schedule.ScheduleError, match="exists"):
        schedule.validate_check("x", check(), {"x": check()}, runs_every(24), TODAY)


def test_expiry_more_than_30_days_ahead_is_refused():
    job = check(until="2026-11-19")
    with pytest.raises(schedule.ScheduleError, match="30 days"):
        schedule.validate_check("x", job, {}, runs_every(24), TODAY)


def test_expiry_in_the_past_is_refused():
    with pytest.raises(schedule.ScheduleError, match="past"):
        schedule.validate_check("x", check(until="2026-10-18"), {}, [], TODAY)


def test_seven_runs_inside_24_hours_is_too_frequent():
    with pytest.raises(schedule.ScheduleError, match="6 runs"):
        schedule.validate_check("x", check(), {}, runs_every(1), TODAY)


def test_six_runs_a_day_is_allowed():
    schedule.validate_check("x", check(), {}, runs_every(4), TODAY)


def test_sixth_active_check_is_refused_but_the_brief_does_not_count():
    jobs = {f"c{i}": check() for i in range(5)} | {"morning-brief": {"kind": "brief"}}
    with pytest.raises(schedule.ScheduleError, match="5 checks"):
        schedule.validate_check("x", check(), jobs, runs_every(24), TODAY)


def test_expired_check_is_detected_the_day_after_its_expiry():
    assert not schedule.is_expired(check(until="2026-10-19"), TODAY)
    assert schedule.is_expired(check(until="2026-10-18"), TODAY)


def test_the_brief_never_expires():
    assert not schedule.is_expired({"kind": "brief"}, TODAY)


# --[ calendar parsing ]------------------------------------------------------


ANALYZE_OUTPUT = """\
  Original form: Mon..Fri 04:00 Europe/Lisbon
Normalized form: Mon..Fri *-*-* 04:00:00 Europe/Lisbon
    Next elapse: Mon 2026-10-19 04:00:00 -03
       (in UTC): Mon 2026-10-19 07:00:00 UTC
       From now: 1 day 4h left
       Iter. #2: Tue 2026-10-20 04:00:00 -03
       (in UTC): Tue 2026-10-20 07:00:00 UTC
       From now: 2 days left
"""


def test_run_times_are_read_from_the_utc_lines():
    assert schedule.parse_run_times(ANALYZE_OUTPUT) == [
        datetime(2026, 10, 19, 7, 0, tzinfo=UTC),
        datetime(2026, 10, 20, 7, 0, tzinfo=UTC),
    ]


# --[ verdicts ]--------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "verdict"),
    [
        ("QUIET\nstill in progress", ("quiet", False)),
        ("NOTIFY\nTCK-123 is in QA", ("notify", False)),
        ("NOTIFY STOP\nTCK-123 is in QA", ("notify", True)),
        ("UNREADABLE\nTracker timed out", ("unreadable", False)),
        ("I think it moved?", ("notify", False)),
        ("", ("notify", False)),
    ],
)
def test_verdict_is_the_first_line_and_unsure_means_notify(text, verdict):
    assert schedule.parse_verdict(text) == verdict


# --[ units ]-----------------------------------------------------------------


def test_timer_fires_the_template_instance_and_catches_up():
    timer = schedule.render_timer("tck-123-qa", check())
    assert "OnCalendar=Mon..Fri 09:00 Europe/Lisbon" in timer
    assert "Persistent=true" in timer
    assert "Unit=retinue-job@tck-123-qa.service" in timer


def test_service_keeps_the_session_daemon_alive_and_finds_claude():
    service = schedule.render_service()
    assert "KillMode=process" in service
    assert "%h/.local/bin" in service
    assert "schedule.py run %i" in service


def test_unreadable_streak_counts_and_resets(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "SCHEDULE_PATH", tmp_path / "schedule.json")
    monkeypatch.setattr(schedule, "check_provider_env", lambda: None)
    monkeypatch.setattr(schedule, "report", lambda *args: "sess")
    schedule.save_jobs({"x": check(until="2026-12-31")})
    now = datetime(2026, 10, 19, 9, 0, tzinfo=UTC)
    answers = iter(["UNREADABLE\nno tracker", "UNREADABLE\nno tracker", "QUIET"])
    monkeypatch.setattr(schedule, "run_check_headless", lambda *a: next(answers))

    schedule.run("x", now)
    schedule.run("x", now)
    assert schedule.load_jobs()["x"]["unreadable_streak"] == 2
    schedule.run("x", now)
    assert schedule.load_jobs()["x"]["unreadable_streak"] == 0


def test_rerender_rewrites_every_unit_and_reloads(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "SCHEDULE_PATH", tmp_path / "schedule.json")
    monkeypatch.setattr(schedule, "UNIT_DIR", tmp_path / "units")
    calls = []
    monkeypatch.setattr(schedule, "systemctl", lambda *args: calls.append(args))
    schedule.save_jobs({"x": check(), "y": check(title="Other")})
    (tmp_path / "units").mkdir()
    (tmp_path / "units" / schedule.timer_name("x")).write_text("stale\n")

    assert schedule.rerender() == ["x", "y"]

    assert (tmp_path / "units" / schedule.timer_name("x")).read_text() == (
        schedule.render_timer("x", check())
    )
    assert (tmp_path / "units" / schedule.SERVICE_NAME).read_text() == (
        schedule.render_service()
    )
    assert calls == [("daemon-reload",)]


# --[ routines ]--------------------------------------------------------------

ROSTER = {"agents": {"admin@personal": {}, "chief@personal": {}}}


def routine(**overrides) -> dict:
    job = {
        "kind": "routine",
        "agent": "admin@personal",
        "calendar": "Mon 08:40 Europe/Lisbon",
        "title": "Expense reports",
        "task": "Run the expense-report skill for today.",
    }
    return job | overrides


def test_routine_without_expiry_passes():
    schedule.validate_routine("reports", routine(), {}, runs_every(168), TODAY, ROSTER)


def test_routine_expiry_may_be_far_ahead():
    job = routine(until="2027-12-31")
    schedule.validate_routine("r", job, {}, runs_every(168), TODAY, ROSTER)


def test_routine_every_minute_is_refused():
    with pytest.raises(schedule.ScheduleError, match="6 runs"):
        schedule.validate_routine(
            "r", routine(calendar="*:*"), {}, runs_every(1 / 60), TODAY, ROSTER
        )


def test_routine_for_an_unlisted_agent_is_refused_naming_valid_ones():
    with pytest.raises(schedule.ScheduleError, match="admin@personal"):
        schedule.validate_routine(
            "r", routine(agent="ghost@x"), {}, runs_every(168), TODAY, ROSTER
        )


def test_routines_do_not_count_toward_active_checks():
    jobs = {f"r{i}": routine() for i in range(9)}
    schedule.validate_check("c", check(), jobs, runs_every(24), TODAY)


def test_routine_with_past_expiry_is_refused():
    with pytest.raises(schedule.ScheduleError, match="past"):
        schedule.validate_routine(
            "r", routine(until="2026-10-01"), {}, runs_every(168), TODAY, ROSTER
        )


def test_routine_expires_only_when_it_has_an_expiry():
    assert not schedule.is_expired(routine(), date(2030, 1, 1))
    assert schedule.is_expired(routine(until="2026-10-20"), date(2026, 10, 21))


def test_describe_shows_agent_and_no_expiry(monkeypatch):
    monkeypatch.setattr(schedule, "next_run_times", lambda calendar, count: [])
    line = schedule.describe({"reports": routine()})[0]
    assert "admin@personal" in line
    assert "no expiry" in line


@pytest.fixture
def routine_run(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "SCHEDULE_PATH", tmp_path / "schedule.json")
    monkeypatch.setattr(schedule, "check_provider_env", lambda: None)
    reports = []
    monkeypatch.setattr(schedule, "report", lambda *args: reports.append(args))
    schedule.save_jobs({"reports": routine()})

    def run(answer):
        calls = []

        def fake_delegate(agent, prompt, routine=None):
            calls.append((agent, routine))
            if isinstance(answer, Exception):
                raise answer
            return f"[{agent}] session s | turns 3 | cost n/a\n{answer}"

        monkeypatch.setattr(schedule, "delegate", fake_delegate)
        schedule.run("reports", datetime(2026, 10, 26, 11, 40, tzinfo=UTC))
        return calls, reports, schedule.load_jobs()["reports"]

    return run


def test_quiet_routine_reaches_nobody(routine_run):
    calls, reports, job = routine_run("QUIET\nNo new receipts.")
    assert calls == [("admin@personal", "reports")]
    assert reports == []
    assert job["last_outcome"] == "quiet"


def test_notify_routine_is_reported_with_the_agents_reply(routine_run):
    _, reports, job = routine_run("NOTIFY\nTwo receipts added.")
    ((job_id, _, finding, footer),) = reports
    assert job_id == "reports"
    assert finding.startswith("NOTIFY\nTwo receipts added.")
    assert "stays scheduled" in footer
    assert job["last_outcome"] == "notify"


def test_failed_routine_is_reported_unreadable_with_its_reason(routine_run):
    error = schedule.DelegationError("admin@personal failed (error_max_turns): ")
    _, reports, job = routine_run(error)
    ((_, _, finding, _),) = reports
    assert finding.startswith("UNREADABLE")
    assert "error_max_turns" in finding
    assert job["unreadable_streak"] == 1


def test_routine_cannot_remove_itself(routine_run):
    routine_run("NOTIFY STOP\nDone forever.")
    assert "reports" in schedule.load_jobs()
