# ----------------------------------------------------------------------------
#  FILE     render_golden.py
#  PURPOSE  Render every operator-visible string, for test_golden.py.
#  PART OF  retinue
#  CREATED  2026-10-18
# ----------------------------------------------------------------------------
#  WHY      The split must change nothing the operator sees. The instance
#           keeps goldens captured from the pre-split code; this renders the
#           same fixed inputs from the engine and prints them as JSON.
#  READ     Runs in its own process against the real instance pointer (the
#           test session imported the engine against the example). Every
#           name here comes from the instance: this file must pass no-leak.
# ----------------------------------------------------------------------------

import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))

import brief
import delegate
import oc_service
import runtime
import schedule
import spawn

INSTANCE = delegate.INSTANCE
NOW = datetime(2026, 10, 19, 4, 0, tzinfo=brief.TZ)
SINCE = NOW - timedelta(hours=24)
PREFS = "PREFERENCES TEXT"
CHECK_JOB = {
    "kind": "check",
    "calendar": f"Mon..Fri 09:00 {INSTANCE.operator['timezone']}",
    "title": "Sample check",
    "task": "Sample task.",
    "until": "2026-10-23",
}


def captured_sessions() -> list:
    """The orchestrator sessions brief and schedule open, captured.

    Nothing reaches a live server or the operator's spawned.json.
    """
    seen = []

    def fake_open(title, message):
        seen.append({"title": title, "text": message})
        return "sess0001"

    brief.open_server_session = fake_open
    oc_service.server_client = lambda: None
    oc_service.server_url = lambda: None
    spawn.record = lambda *args, **kwargs: None
    return seen


def brief_renders(tmp: Path) -> dict:
    seen = captured_sessions()
    brief.RUNS_PATH = tmp / "runs.json"
    brief.PREFERENCES_PATH = tmp / "preferences.md"
    brief.BOOKMARKS_PATH = tmp / "bookmarks.json"
    brief.LEDGER_PATH = tmp / "ledger.md"
    brief.PREFERENCES_PATH.write_text(PREFS)
    brief.start(NOW)

    brief.delegate = lambda agent, prompt: (
        f"[{agent}] session x | turns 1 | cost $0.1000 est.\nNOTHING TO ACT ON"
    )
    brief.read_budget = lambda: "copilot 2026-10: work 1.4/2000, personal 0.0/1000"
    gather_output = brief.gather(NOW)

    brief.RUNS_PATH.unlink()
    brief.PREFERENCES_PATH.unlink()
    brief.start(NOW)
    renders = {
        f"brief.agent_prompt.{INSTANCE.agent(agent)['role']}": brief.agent_prompt(
            agent, SINCE, PREFS
        )
        for agent in brief.BRIEF["agents"]
    }
    return renders | {
        "brief.session_prompt": brief.SESSION_PROMPT,
        "brief.preferences_missing_prompt": brief.PREFERENCES_MISSING_PROMPT,
        "brief.start_session": seen[0],
        "brief.start_session_no_preferences": seen[1],
        "brief.gather_output": gather_output,
        "brief.copilot_ok": brief.budget_line(
            "copilot 2026-10: work 1.4/2000, personal 0.0/1000"
        ),
        "brief.copilot_flagged": brief.budget_line(
            "copilot 2026-10: work 1650.0/2000, personal 900.0/1000"
        ),
    }


def schedule_renders() -> dict:
    seen = captured_sessions()
    # The check run itself is an `opencode run`; only what it is given is
    # rendered, so nothing starts.
    schedule.report("sample-check", CHECK_JOB, "NOTIFY\nfinding", "FOOTER")
    return {
        "schedule.service_unit": schedule.render_service(),
        "schedule.timer_unit": schedule.render_timer("sample-check", CHECK_JOB),
        "schedule.timer_name": schedule.timer_name("sample-check"),
        "schedule.service_name": schedule.SERVICE_NAME,
        "schedule.brief_calendar": schedule.BRIEF_CALENDAR,
        "schedule.check_prompt": schedule.check_prompt("sample-check", CHECK_JOB),
        "schedule.check_tools": list(schedule.CHECK_TOOLS),
        "schedule.report_session": seen[0],
    }


def main() -> None:
    renders = {
        "delegate.note": delegate.DELEGATION_NOTE,
        "delegate.tools": list(
            delegate.run_tools({"max_turns": 20, "allowed_tools": ["Read", "Grep"]})
        ),
        "delegate.gate_hooks": list(runtime.GATE_HOOKS),
        "spawn.handoff_note": spawn.HANDOFF_NOTE,
        "spawn.handoff_message": spawn.build_opencode_handoff_message(
            "ses_SID", "PROVIDER", "ANSWER"
        ),
    }
    with tempfile.TemporaryDirectory() as tmp:
        renders |= brief_renders(Path(tmp))
    renders |= schedule_renders()
    sys.stdout.write(json.dumps(renders, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
