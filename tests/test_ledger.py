# ledger: append-only OpenCode spend log, pure functions over tmp_path data.

import json
import os
import stat
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import ledger

LOCAL_TZ = ZoneInfo("America/Sao_Paulo")  # UTC-3, no DST
NOW = datetime(2026, 11, 15, 12, 0, tzinfo=LOCAL_TZ)
ROSTER = {
    "providers": {
        "deepseek": {
            "monthly_limit_usd": 10,
            "prices": {"models": {"chat": {"input": 2, "output": 4}}},
        },
        "nolimit": {"prices": {"models": {"chat": {"input": 2, "output": 4}}}},
        "nopriced": {"monthly_limit_usd": 10},
    }
}


def entry(
    cost, provider="deepseek", priced=True, ts=NOW, task=None, agent="a@acme",
    session="s1",
) -> dict:  # fmt: skip
    return ledger.make_entry(
        agent, "acme", provider, "m", session, 2, cost, priced, ts, task=task
    )


# --[ 1. file ]----------------------------------------------------------------


def test_append_then_read_round_trips(tmp_path):
    path = tmp_path / "ledger"
    ledger.append(path, entry(1.5))
    ledger.append(path, entry(2.5))
    assert [e["cost_usd"] for e in ledger.read_months(path, NOW, NOW, LOCAL_TZ)] == [
        1.5,
        2.5,
    ]


def test_append_creates_the_file_private(tmp_path):
    path = tmp_path / "ledger"
    ledger.append(path, entry(1))
    assert stat.S_IMODE(os.stat(ledger.month_path(path, NOW)).st_mode) == 0o600


def test_append_writes_one_json_line(tmp_path):
    path = tmp_path / "ledger"
    ledger.append(path, entry(1))
    lines = ledger.month_path(path, NOW).read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["agent"] == "a@acme"


def test_read_missing_file_is_empty(tmp_path):
    assert ledger.read(tmp_path / "nope.jsonl") == []


def test_read_skips_a_corrupt_line_and_keeps_the_rest(tmp_path, caplog):
    path = tmp_path / "ledger"
    ledger.append(path, entry(1))
    with ledger.month_path(path, NOW).open("a") as f:
        f.write("{not json\n")
    ledger.append(path, entry(2))
    assert [e["cost_usd"] for e in ledger.read_months(path, NOW, NOW, LOCAL_TZ)] == [
        1,
        2,
    ]
    assert "corrupt" in caplog.text


def test_read_skips_a_line_that_is_not_an_object(tmp_path):
    path = tmp_path / "ledger"
    path.mkdir()
    (path / "2026-11.jsonl").write_text("[1]\n")
    assert ledger.read_months(path, NOW, NOW, LOCAL_TZ) == []


# --[ 2. entry ]---------------------------------------------------------------


def test_make_entry_has_the_documented_keys():
    e = entry(1.0)
    assert set(e) == {
        "ts", "agent", "org", "unattributed", "provider", "model", "tier", "task",
        "session_id", "turns", "cost_usd", "priced",
    }  # fmt: skip
    assert e["ts"] == "2026-11-15T12:00:00-03:00"
    assert e["tier"] is None
    assert e["task"] is None


def test_make_entry_records_the_task_when_one_gave_it():
    e = ledger.make_entry("a", "o", "p", "m", None, 1, 0.5, True, NOW, task="t-3")
    assert e["task"] == "task-3"


def test_task_key_reads_every_task_form_as_task_n():
    for given in (3, "3", "t-3", "task-3", " Task-3 "):
        assert ledger.task_key(given) == "task-3"
    assert ledger.task_key("ACME-12") == "ACME-12"
    assert ledger.task_key("") is None and ledger.task_key(None) is None


def test_make_entry_records_the_tier_when_one_chose_the_model():
    e = ledger.make_entry("a", "o", "p", "m", None, 1, 0.5, True, NOW, tier="smart")
    assert e["tier"] == "smart"


def test_the_tier_round_trips_through_the_file(tmp_path):
    path = tmp_path / "ledger"
    ledger.append(path, ledger.make_entry(
        "a", "o", "p", "m", "s", 1, 1.0, True, NOW, tier="fast"))  # fmt: skip
    assert ledger.read_months(path, NOW, NOW, LOCAL_TZ)[0]["tier"] == "fast"


def test_an_entry_written_before_tiers_still_reads(tmp_path):
    path = tmp_path / "ledger"
    legacy = {k: v for k, v in entry(1.0).items() if k != "tier"}
    path.mkdir()
    (path / "2026-11.jsonl").write_text(json.dumps(legacy) + "\n")
    assert ledger.read_months(path, NOW, NOW, LOCAL_TZ)[0]["agent"] == "a@acme"
    assert ledger.month_totals(
        ledger.read_months(path, NOW, NOW, LOCAL_TZ), NOW, LOCAL_TZ
    ) == {"deepseek": 1.0}


def test_make_entry_unpriced_has_no_cost():
    e = ledger.make_entry("a", "o", "p", "m", None, 1, 0.5, False, NOW)
    assert e["cost_usd"] is None and e["priced"] is False


# --[ 3. totals ]--------------------------------------------------------------


def test_month_totals_sum_priced_entries_per_provider():
    entries = [entry(1.5), entry(2.5), entry(4, provider="other")]
    assert ledger.month_totals(entries, NOW, LOCAL_TZ) == {
        "deepseek": 4.0,
        "other": 4.0,
    }


def test_month_totals_ignore_unpriced_entries():
    entries = [entry(1.0), entry(None, priced=False)]
    assert ledger.month_totals(entries, NOW, LOCAL_TZ) == {"deepseek": 1.0}


def test_month_totals_exclude_the_subscription():
    entries = [entry(9, provider="subscription")]
    assert ledger.month_totals(entries, NOW, LOCAL_TZ) == {}


def test_month_boundary_uses_the_instance_zone_not_utc():
    # 2026-12-01T01:00Z is still 30 Nov 22:00 in local zone: November.
    late = datetime(2026, 12, 1, 1, 0, tzinfo=ZoneInfo("UTC"))
    # 2026-11-01T01:00Z is 31 Oct 22:00 in local zone: October.
    early = datetime(2026, 11, 1, 1, 0, tzinfo=ZoneInfo("UTC"))
    entries = [entry(3, ts=late), entry(7, ts=early)]
    assert ledger.month_totals(entries, NOW, LOCAL_TZ) == {"deepseek": 3.0}


def test_month_totals_skip_entries_with_an_unreadable_ts():
    bad = entry(5)
    bad["ts"] = "yesterday"
    assert ledger.month_totals([bad, entry(1)], NOW, LOCAL_TZ) == {"deepseek": 1.0}


def test_report_shows_totals_and_the_subscription_as_unmetered():
    lines = ledger.report_lines([entry(1.5), entry(2.5)], NOW, LOCAL_TZ)
    assert any("deepseek" in x and "4.00" in x for x in lines)
    assert any("subscription" in x and "unmetered" in x for x in lines)


def test_a_free_provider_is_reported_with_its_runs_and_a_cost_of_zero():
    local = [entry(0, provider="local") for _ in range(10)]
    lines = ledger.report_lines(local + [entry(1.5)], NOW, LOCAL_TZ)
    assert "local: $0.00 (10 runs)" in lines
    assert "deepseek: $1.50 (1 run)" in lines


def test_a_zero_priced_run_is_booked_as_priced():
    e = ledger.make_entry(
        "a", "o", "local", "local/gpt-oss-20b", None, 1, 0.0, True, NOW
    )
    assert e["priced"] is True and e["cost_usd"] == 0.0


# --[ 4. budget ]--------------------------------------------------------------


def check(entries, provider="deepseek", model="deepseek/chat"):
    return ledger.check_budget(ROSTER, entries, provider, model, NOW, LOCAL_TZ)


def test_under_the_limit_is_allowed():
    assert check([entry(9.99)]) is None


def test_exactly_at_the_limit_is_refused_naming_all_three():
    reason = check([entry(6), entry(4)])
    assert reason is not None
    assert "deepseek" in reason and "10.00" in reason and "limit" in reason


def test_over_the_limit_is_refused():
    assert check([entry(11)]) is not None


def test_last_months_spend_does_not_count():
    old = datetime(2026, 10, 31, 12, 0, tzinfo=LOCAL_TZ)
    assert check([entry(50, ts=old)]) is None


def test_unpriced_entries_do_not_count_toward_the_limit():
    assert check([entry(None, priced=False)] * 3) is None


def test_limit_with_an_unpriced_model_is_refused():
    reason = check([], model="deepseek/other")
    assert reason is not None and "price" in reason


def test_limit_on_a_provider_with_no_prices_at_all_is_refused():
    assert check([], provider="nopriced", model="x") is not None


def test_no_limit_is_always_allowed():
    assert check([entry(1000, provider="nolimit")], "nolimit", "chat") is None


def test_no_limit_and_unpriced_model_is_allowed():
    assert check([], "nolimit", "other") is None


def test_the_subscription_is_never_refused():
    roster = {"providers": {"subscription": {"monthly_limit_usd": 1}}}
    args = (roster, [entry(9, provider="subscription")], "subscription")
    assert ledger.check_budget(*args, "claude-agent/haiku", NOW, LOCAL_TZ) is None


def test_month_totals_are_unchanged_by_the_tier():
    smart = ledger.make_entry("a", "o", "deepseek", "m", "s", 1, 2.0, True, NOW,
                              tier="smart")  # fmt: skip
    fast = ledger.make_entry("a", "o", "deepseek", "m", "s", 1, 1.0, True, NOW,
                             tier="fast")  # fmt: skip
    assert ledger.month_totals([smart, fast], NOW, LOCAL_TZ) == {"deepseek": 3.0}


def test_month_totals_trust_the_priced_flag_over_a_stray_cost():
    stray = entry(5, priced=False)
    stray["cost_usd"] = 5
    assert ledger.month_totals([stray], NOW, LOCAL_TZ) == {}


# --[ task cost ]---------------------------------------------------------------


def test_task_cost_sums_priced_spend_per_task():
    entries = [
        entry(1.5, task="t-1"),
        entry(2.5, task="t-1"),
        entry(3.0, task="t-2"),
        entry(0.5, task=None),  # no task: omitted
        entry(1.0, priced=False, task="t-3"),  # unpriced: omitted
        entry(2.0, provider="subscription", task="t-4"),  # subscription: omitted
    ]
    assert ledger.task_cost(entries, NOW, LOCAL_TZ) == {"task-1": 4.0, "task-2": 3.0}


def test_task_cost_ignores_entries_outside_the_month():
    old = entry(10.0, task="t-1", ts=datetime(2026, 10, 15, tzinfo=LOCAL_TZ))
    assert ledger.task_cost([old], NOW, LOCAL_TZ) == {}


def test_task_cost_empty_when_no_priced_task_entries():
    entries = [entry(1.0, task=None), entry(2.0, priced=False, task="t-1")]
    assert ledger.task_cost(entries, NOW, LOCAL_TZ) == {}


def test_task_cost_lines_prints_per_task_and_total():
    entries = [
        entry(1.5, task="t-1"),
        entry(3.0, task="t-2"),
    ]
    lines = ledger.task_cost_lines(entries, NOW, LOCAL_TZ)
    assert lines[0].startswith("task-2: $3.00")
    assert lines[1].startswith("task-1: $1.50")
    assert "total: $4.50" in lines


def test_task_cost_lines_count_activations_agents_and_providers():
    entries = [
        # one session's ticks are one activation
        entry(1.0, task="task-1", session="ses_a"),
        entry(0.5, task="task-1", session="ses_a"),
        entry(2.0, task="t-1", session="ses_b", agent="b@acme", provider="nolimit"),
        # a subscription run is an activation with no priced cost
        entry(None, task="task-1", session="ses_c", provider="subscription",
              priced=False),
        entry(0.25, task="task-2", session="ses_d"),
        entry(4.0, task=None, session="ses_e"),
        entry(1.0, task=None, session="ses_f", agent="b@acme"),
    ]  # fmt: skip
    lines = ledger.task_cost_lines(entries, NOW, LOCAL_TZ)
    assert lines[0] == (
        "task-1: $3.50, 3 activations, agents a@acme, b@acme, "
        "providers deepseek, nolimit, subscription"
    )
    assert lines[1] == "task-2: $0.25, 1 activation, agents a@acme, providers deepseek"
    assert lines[2] == (
        "no task: $5.00, 2 activations, agents a@acme, b@acme, providers deepseek"
    )
    assert lines[-1] == "total: $8.75"


def test_task_cost_lines_without_any_task_still_show_untagged_spend():
    lines = ledger.task_cost_lines([entry(2.0)], NOW, LOCAL_TZ)
    assert lines == [
        "no task: $2.00, 1 activation, agents a@acme, providers deepseek",
        "total: $2.00",
    ]


def test_month_of_reads_a_month_argument():
    when = ledger.month_moment("2026-10", LOCAL_TZ)
    assert (when.year, when.month) == (2026, 10)
    assert when.tzinfo == LOCAL_TZ


def test_a_bad_month_argument_is_refused():
    import pytest

    with pytest.raises(ValueError, match="YYYY-MM"):
        ledger.month_moment("October", LOCAL_TZ)


# --[ command line ]--------------------------------------------------------


def test_report_command_prints_this_months_spend(tmp_path):
    import shutil
    import subprocess
    import sys
    from datetime import datetime, timezone
    from pathlib import Path

    engine = Path(__file__).resolve().parent.parent
    home = tmp_path / "home"
    inst = tmp_path / "inst"
    shutil.copytree(engine / "instance.example", inst)
    (home / ".config/retinue").mkdir(parents=True)
    (home / ".config/retinue/instance").symlink_to(inst)
    (inst / "shared-context").mkdir(exist_ok=True)
    now = datetime.now(timezone.utc)
    entry = {
        "ts": now.isoformat(),
        "agent": "a@o",
        "org": "o",
        "provider": "deepseek",
        "model": "deepseek/m",
        "session_id": "s",
        "turns": 1,
        "cost_usd": 0.18,
        "priced": True,
    }
    (inst / "shared-context" / "opencode-ledger.jsonl").write_text(
        json.dumps(entry) + "\n"
    )
    done = subprocess.run(
        [sys.executable, str(engine / "bin" / "ledger.py"), "report"],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "deepseek: $0.18" in done.stdout
    assert "subscription: unmetered" in done.stdout


# --[ 1.1 attribution ]--------------------------------------------------------


def test_attribute_keeps_a_roster_id():
    assert ledger.attribute("a@acme", {"a@acme"}) == ("a@acme", False)


def test_attribute_refuses_a_label_outside_the_roster_and_never_logs_it(caplog):
    assert ledger.attribute("Plan@acme", {"a@acme"}) == (None, True)
    assert "Plan" not in caplog.text


def test_attribute_of_nothing_is_unattributed():
    assert ledger.attribute("", {"a@acme"}) == (None, True)
    assert ledger.attribute(None, None) == (None, True)


def test_attribute_without_a_roster_keeps_the_label():
    assert ledger.attribute("x", None) == ("x", False)


def test_make_entry_writes_a_persona_label_as_null(caplog):
    e = ledger.make_entry("Plan@acme", "acme", "p", "m", None, 1, 0.5, True, NOW,
                          known={"a@acme"})  # fmt: skip
    assert e["agent"] is None and e["unattributed"] is True
    assert e["org"] == "acme" and e["cost_usd"] == 0.5
    assert "Plan" not in json.dumps(e) and "Plan" not in caplog.text


# --[ 3.1 monthly files ]------------------------------------------------------

LATE_NOV = datetime(2026, 12, 1, 1, 0, tzinfo=ZoneInfo("UTC"))  # 30 Nov 22:00 local
DEC = datetime(2026, 12, 1, 12, 0, tzinfo=LOCAL_TZ)


def test_append_files_each_row_by_its_own_month(tmp_path):
    base = tmp_path / "ledger"
    ledger.append(base, entry(3, ts=LATE_NOV), LOCAL_TZ)
    ledger.append(base, entry(7, ts=DEC), LOCAL_TZ)
    assert sorted(p.name for p in base.glob("*.jsonl")) == [
        "2026-11.jsonl",
        "2026-12.jsonl",
    ]


def test_read_months_spans_the_boundary_with_each_row_once(tmp_path):
    base = tmp_path / "ledger"
    ledger.append(base, entry(3, ts=LATE_NOV), LOCAL_TZ)
    ledger.append(base, entry(7, ts=DEC), LOCAL_TZ)
    rows = ledger.read_months(
        base, datetime(2026, 11, 1, tzinfo=LOCAL_TZ), DEC, LOCAL_TZ
    )
    assert [r["cost_usd"] for r in rows] == [3, 7]


def test_read_window_counts_each_row_once_and_sorts_oldest_first(tmp_path):
    base = tmp_path / "ledger"
    ledger.append(base, entry(7, ts=DEC), LOCAL_TZ)
    ledger.append(base, entry(3, ts=LATE_NOV), LOCAL_TZ)
    since = datetime(2026, 11, 30, tzinfo=LOCAL_TZ)
    rows = ledger.read_window(base, since, DEC, LOCAL_TZ)
    assert [r["cost_usd"] for r in rows] == [3, 7]


def test_read_window_starts_at_its_own_since(tmp_path):
    base = tmp_path / "ledger"
    ledger.append(base, entry(3, ts=LATE_NOV), LOCAL_TZ)
    ledger.append(base, entry(7, ts=DEC), LOCAL_TZ)
    since = datetime(2026, 11, 30, 23, 0, tzinfo=LOCAL_TZ)
    assert [r["cost_usd"] for r in ledger.read_window(base, since, DEC, LOCAL_TZ)] == [
        7
    ]


def test_the_legacy_file_is_read_beside_the_monthly_files_and_never_written(tmp_path):
    base = tmp_path / "ledger"
    legacy = ledger.legacy_path(base)
    legacy.write_text(json.dumps(entry(1, ts=NOW)) + "\n")
    before = legacy.read_text()
    ledger.append(base, entry(2, ts=NOW), LOCAL_TZ)
    assert legacy.read_text() == before
    since = datetime(2026, 11, 1, tzinfo=LOCAL_TZ)
    rows = ledger.read_window(base, since, NOW, LOCAL_TZ)
    assert sorted(r["cost_usd"] for r in rows) == [1, 2]
    totals = ledger.month_totals(
        ledger.read_months(base, NOW, NOW, LOCAL_TZ), NOW, LOCAL_TZ
    )
    assert totals == {"deepseek": 3.0}
