import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import ledger
import usage_report as ur


def entry(
    agent: str, session: str, when: datetime, provider: str = "claude", cost=None
):
    return ledger.make_entry(
        agent, agent.split("@")[1], provider, "m", session, 3, cost, cost is not None,
        when,
    )  # fmt: skip


def test_rows_of_an_agent_come_from_its_ledger_entries():
    when = datetime(2026, 10, 17, 12, tzinfo=ur.TZ)
    entries = [
        entry("planner@acme", "ses_a", when),
        entry("planner@acme", "ses_b", when),
    ]
    rows = ur.report_rows(entries, [])
    assert len(rows) == 1
    assert rows[0].startswith("2026-10-17  planner@acme")
    assert " direct " in rows[0] and "2 runs" in rows[0] and "6 turns" in rows[0]


def test_the_delegation_log_splits_delegated_from_direct():
    when = datetime(2026, 10, 17, 12, tzinfo=ur.TZ)
    entries = [
        entry("planner@acme", "ses_d", when),
        entry("planner@acme", "ses_s", when),
    ]
    log = [{"at": when.timestamp(), "agent": "planner@acme", "session_id": "ses_d"}]
    totals = ur.aggregate(entries, log)
    assert totals[("2026-10-17", "planner@acme", "delegated", "claude")]["runs"] == 1
    assert totals[("2026-10-17", "planner@acme", "direct", "claude")]["runs"] == 1


def test_a_failed_delegation_is_counted_apart():
    when = datetime(2026, 10, 17, 12, tzinfo=ur.TZ)
    log = [{"at": when.timestamp(), "agent": "planner@acme", "session_id": None,
            "error": "refused"}]  # fmt: skip
    totals = ur.aggregate([], log)
    assert totals == {("2026-10-17", "planner@acme", "failed", "-"): {
        "runs": 1, "turns": 0, "cost": 0.0}}  # fmt: skip


def test_priced_runs_sum_their_cost():
    when = datetime(2026, 10, 17, 12, tzinfo=ur.TZ)
    entries = [entry("a@acme", f"ses_{n}", when, "deepseek", 0.5) for n in range(3)]
    assert (
        ur.aggregate(entries, [])[("2026-10-17", "a@acme", "direct", "deepseek")][
            "cost"
        ]
        == 1.5
    )


def test_days_are_in_the_operator_zone_not_utc(monkeypatch):
    from zoneinfo import ZoneInfo

    monkeypatch.setattr(ur, "TZ", ZoneInfo("America/Lima"))
    # 01:30 UTC on the 17th is still the 16th at UTC-5.
    assert ur.local_day({"ts": "2026-10-17T01:30:00+00:00"}) == "2026-10-16"


FAKE_CLAUDE = Path("/opt/fake/bin/claude")
LOGINS = [Path("/c/one/.claude"), Path("/c/two/.claude-corp")]
USAGE_STDOUT = "Current session: 12% used\nWeekly limit: 40% used\nTip: be brief\n"


def record_usage_call(monkeypatch, stdout: str = USAGE_STDOUT) -> list:
    """Replace subprocess.run; return the list of (argv, kwargs) it receives."""
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    monkeypatch.setattr(ur, "CLAUDE_BIN", FAKE_CLAUDE)
    monkeypatch.setattr(ur.subprocess, "run", fake_run)
    return calls


def test_usage_command_argv_is_pinned(monkeypatch):
    calls = record_usage_call(monkeypatch)
    ur.current_limits()
    assert len(calls) == 1
    argv, _ = calls[0]
    assert argv == ["/opt/fake/bin/claude", "-p", "/usage", "--max-turns", "1"]


def test_usage_command_kwargs_are_pinned(monkeypatch):
    calls = record_usage_call(monkeypatch)
    ur.current_limits()
    _, kwargs = calls[0]
    kwargs.pop("env")  # login env is pinned in the per-login test below
    # No timeout.
    assert kwargs == {
        "capture_output": True,
        "text": True,
        "check": False,
        "cwd": Path.home(),
    }


def test_usage_command_runs_once_per_login_with_that_login_set(monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/elsewhere/claude")
    calls = record_usage_call(monkeypatch)
    monkeypatch.setattr(ur.INSTANCE, "claude_config_dirs", lambda: LOGINS)
    ur.current_limits()
    assert len(calls) == 2
    for (argv, kwargs), login in zip(calls, LOGINS):
        assert argv == [str(FAKE_CLAUDE), "-p", "/usage", "--max-turns", "1"]
        assert kwargs["env"]["CLAUDE_CONFIG_DIR"] == str(login)
        del kwargs["env"]
        assert kwargs == {
            "capture_output": True,
            "text": True,
            "check": False,
            "cwd": Path.home(),
        }


def test_limits_come_as_one_block_per_login(monkeypatch):
    record_usage_call(monkeypatch)
    monkeypatch.setattr(ur.INSTANCE, "claude_config_dirs", lambda: LOGINS)
    assert ur.current_limits() == (
        ".claude:\nCurrent session: 12% used\nWeekly limit: 40% used\n"
        ".claude-corp:\nCurrent session: 12% used\nWeekly limit: 40% used"
    )


def test_a_login_without_used_lines_is_unavailable_and_hides_no_other(monkeypatch):
    calls = record_usage_call(monkeypatch)
    monkeypatch.setattr(ur.INSTANCE, "claude_config_dirs", lambda: LOGINS)
    real_run = ur.subprocess.run

    def run(argv, **kwargs):
        done = real_run(argv, **kwargs)
        if kwargs["env"]["CLAUDE_CONFIG_DIR"] == str(LOGINS[1]):
            done.stdout = "Please log in\n"
        return done

    monkeypatch.setattr(ur.subprocess, "run", run)
    assert ur.current_limits() == (
        ".claude:\nCurrent session: 12% used\nWeekly limit: 40% used\n"
        ".claude-corp:\nlimits unavailable"
    )
    assert len(calls) == 2


def test_the_report_includes_cost_per_task(tmp_path):
    from datetime import datetime

    import ledger

    now = datetime.now(ur.TZ)
    base = tmp_path / "ledger"
    for task, cost in (("task-4", 1.25), (None, 0.5)):
        ledger.append(base, ledger.make_entry(
            "a@acme", "acme", "deepseek", "m", f"ses_{cost}", 1, cost, True, now,
            task=task,
        ))  # fmt: skip
    lines = ur.task_cost_block(base, now)
    assert lines[0] == "Cost per task this month:"
    assert lines[1].startswith("task-4: $1.25, 1 activation")
    assert lines[2].startswith("no task: $0.50")
    assert lines[-1] == "total: $1.75"


def test_an_empty_ledger_reports_no_task_cost(tmp_path):
    from datetime import datetime

    lines = ur.task_cost_block(tmp_path / "none", datetime.now(ur.TZ))
    assert lines == ["Cost per task this month:", "total: $0.00"]
