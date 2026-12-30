# ----------------------------------------------------------------------------
#  FILE     schedule.py
#  PURPOSE  Add, list, remove and run the orchestrator's scheduled jobs.
#  PART OF  retinue
#  CREATED  2026-10-17
# ----------------------------------------------------------------------------
#  WHY      The operator asks for checks in conversation ("tell me when
#           ticket 123 reaches QA"); a systemd timer per job makes them
#           outlive the session. The morning brief is just the first job.
#  READ     Jobs are added only on the operator's request (the
#           orchestrator's CLAUDE.md). Unit names, the check prompt and the
#           brief calendar come from the instance.
#  GOTCHA   A check runs headless (`opencode run`), which can never reach
#           the phone; only a NOTIFY/UNREADABLE verdict opens a session, and
#           the engine then notifies the operator through bin/notify.py
#           (self-notify D4). The job's `last_notified` says whether it went.
#  GOTCHA   The service needs KillMode=process, or systemd kills the
#           background session's daemon the moment `run` exits.
# ----------------------------------------------------------------------------
"""The orchestrator's scheduled jobs: one systemd user timer per job.

Usage:
    python3 bin/schedule.py add <id> "<calendar>" "<title>" "<task>" <until>
    python3 bin/schedule.py add-routine <id> <agent> "<calendar>" "<title>" "<task>" [<until>]
    python3 bin/schedule.py add-brief
    python3 bin/schedule.py list
    python3 bin/schedule.py remove <id>
    python3 bin/schedule.py rerender          # units back in line with the engine
    python3 bin/schedule.py run <id>          # timer entry only

<calendar> is a systemd OnCalendar expression with a time zone, e.g.
"Mon..Fri 09:00 Europe/Lisbon". <until> is YYYY-MM-DD: required for a
check, optional for a routine.
"""

import json
import logging
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import brief
import doctor
import ledger
import notify
import state_paths
from delegate import (
    NOT_REACHED_MODEL,
    RETRYABLE_PROVIDER_FAILURES,
    agent_provider_block,
    delegate,
    error_summary,
    resolve_tier,
)
from delegate import (
    _opencode_attempts as opencode_attempts,
)
from delegate import (
    _record_spend as record_spend,
)
from headless import RunSpec
from headless_opencode import (
    DEFAULT_ACCOUNTS_ROOT as ACCOUNTS_ROOT,
)
from headless_opencode import (
    account_dir,
    prepare_account,
    run_opencode,
)
from instance import InstanceError, require_opencode_bin
from model_tiers import budget_passes
from provider_health import with_health
from runtime import (
    DELEGATED_ENV,
    INSTANCE,
    INSTANCE_HOME,
    LEDGER_PATH,
    OPENCODE_PLUGIN_DIR,
    DelegationError,
    check_provider_env,
)

logger = logging.getLogger("schedule")

SCHEDULE_PATH = state_paths.state_path(INSTANCE_HOME, "schedule.json")
UNIT_DIR = Path.home() / ".config/systemd/user"
UNIT_PREFIX = INSTANCE.unit_prefix()
SERVICE_NAME = f"{UNIT_PREFIX}@.service"
DISPLAY = INSTANCE.orchestrator["display"]

BRIEF_ID = brief.BRIEF_ID
BRIEF_CALENDAR = INSTANCE.brief["calendar"]

JOB_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
MAX_ACTIVE_CHECKS = 5
MAX_EXPIRY_DAYS = 30
MAX_RUNS_PER_DAY = 6
CHECK_MAX_TURNS = 15
# Read files and delegate, nothing else: on OpenCode these become the run
# agent's rules (read, grep, glob, list, and `python3 bin/delegate.py *`).
CHECK_TOOLS = ("Read", "Bash(python3 bin/delegate.py:*)")
VERDICTS = ("NOTIFY", "QUIET", "UNREADABLE")


class ScheduleError(Exception):
    """A job that must not be added, or a run that cannot proceed."""


def load_jobs() -> dict:
    if not SCHEDULE_PATH.exists():
        return {}
    return json.loads(SCHEDULE_PATH.read_text())["jobs"]


def save_jobs(jobs: dict) -> None:
    SCHEDULE_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"jobs": jobs}, indent=2, ensure_ascii=False)
    SCHEDULE_PATH.write_text(text + "\n")


# --[ 1. limits ]-------------------------------------------------------------
#
# No cost cap exists on the subscription, so check usage is bounded by what
# can be counted: expiry, frequency and how many checks are live (design D8
# of scheduled-checks). Routines run only on the operator's request and keep
# only the frequency cap, as a typo guard. The brief is exempt from all.


def validate_common(job_id: str, job: dict, jobs: dict, run_times: list) -> None:
    if not JOB_ID.fullmatch(job_id):
        raise ScheduleError(
            f"Bad id {job_id!r}: lowercase letters, digits and '-', at most 40."
        )
    if job_id in jobs:
        raise ScheduleError(f"Job {job_id} exists; remove it first.")
    window = run_times[: MAX_RUNS_PER_DAY + 1]
    if len(window) > MAX_RUNS_PER_DAY and window[-1] - window[0] < timedelta(hours=24):
        raise ScheduleError(
            f"{job['calendar']!r} runs more than {MAX_RUNS_PER_DAY} runs in 24 h."
        )


def validate_until(job: dict, today: date) -> date | None:
    if "until" not in job:
        return None
    until = date.fromisoformat(job["until"])
    if until < today:
        raise ScheduleError(f"Expiry {until} is in the past.")
    return until


def validate_check(
    job_id: str, job: dict, jobs: dict, run_times: list, today: date
) -> None:
    validate_common(job_id, job, jobs, run_times)
    if "until" not in job:
        raise ScheduleError("A check needs an expiry.")
    until = validate_until(job, today)
    if until > today + timedelta(days=MAX_EXPIRY_DAYS):
        raise ScheduleError(f"Expiry {until} is more than 30 days ahead.")
    active = sum(1 for other in jobs.values() if other["kind"] == "check")
    if active >= MAX_ACTIVE_CHECKS:
        raise ScheduleError(
            f"Already {MAX_ACTIVE_CHECKS} checks active; remove one first."
        )


def validate_routine(
    job_id: str, job: dict, jobs: dict, run_times: list, today: date, roster: dict
) -> None:
    validate_common(job_id, job, jobs, run_times)
    if job["agent"] not in roster["agents"]:
        valid = ", ".join(sorted(roster["agents"]))
        raise ScheduleError(f"Unknown agent {job['agent']!r}. Valid: {valid}")
    validate_until(job, today)


def is_expired(job: dict, today: date) -> bool:
    # The brief never expires; a routine only when it was given an expiry.
    if job["kind"] == "brief" or "until" not in job:
        return False
    return date.fromisoformat(job["until"]) < today


def parse_run_times(analyze_output: str) -> list:
    stamps = re.findall(r"\(in UTC\): \w+ (\S+ \S+) UTC", analyze_output)
    return [
        datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc) for stamp in stamps
    ]


def next_run_times(calendar: str, count: int) -> list:
    done = subprocess.run(
        ["systemd-analyze", "calendar", f"--iterations={count}", calendar],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise ScheduleError(f"Invalid calendar {calendar!r}: {done.stderr.strip()}")
    return parse_run_times(done.stdout)


# --[ 2. units ]--------------------------------------------------------------
#
# One template service for every job, one timer per job. Timers are the
# only per-job files, so removing a job is disable + delete.


def render_service() -> str:
    return f"""\
[Unit]
Description={DISPLAY} scheduled job %i

[Service]
Type=oneshot
WorkingDirectory={INSTANCE_HOME}
# No ~/.local/bin on a unit's PATH by default; claude lives there.
Environment=PATH=%h/.local/bin:/usr/bin:/bin
ExecStart=/usr/bin/python3 {INSTANCE_HOME}/bin/schedule.py run %i
# The background session's daemon must outlive this oneshot.
KillMode=process
# A routine does real work (exports, drafts); a check is minutes.
TimeoutStartSec=60min
"""


def render_timer(job_id: str, job: dict) -> str:
    return f"""\
[Unit]
Description={DISPLAY} job {job_id}: {job["title"]}

[Timer]
OnCalendar={job["calendar"]}
# Catch up once after the machine was off at the scheduled time.
Persistent=true
Unit={UNIT_PREFIX}@{job_id}.service

[Install]
WantedBy=timers.target
"""


def timer_name(job_id: str) -> str:
    return f"{UNIT_PREFIX}-{job_id}.timer"


def systemctl(*args: str) -> None:
    subprocess.run(["systemctl", "--user", *args], check=True)


def install(job_id: str, job: dict) -> None:
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    (UNIT_DIR / SERVICE_NAME).write_text(render_service())
    (UNIT_DIR / timer_name(job_id)).write_text(render_timer(job_id, job))
    systemctl("daemon-reload")
    systemctl("enable", "--now", timer_name(job_id))


def rerender() -> list:
    """Rewrite the service and every job's timer from schedule.json.

    Idempotent and local: it changes no job, enables nothing new, and only
    brings installed units back in line with the engine (doctor marks it
    safe). Returns the job ids re-rendered.
    """
    jobs = load_jobs()
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    (UNIT_DIR / SERVICE_NAME).write_text(render_service())
    for job_id, job in jobs.items():
        (UNIT_DIR / timer_name(job_id)).write_text(render_timer(job_id, job))
    systemctl("daemon-reload")
    return list(jobs)


def uninstall(job_id: str) -> None:
    subprocess.run(
        ["systemctl", "--user", "disable", "--now", timer_name(job_id)], check=False
    )
    (UNIT_DIR / timer_name(job_id)).unlink(missing_ok=True)
    systemctl("daemon-reload")


# --[ 3. checks ]-------------------------------------------------------------
#
# A check is a headless orchestrator run that answers with a verdict; the
# phone
# hears only NOTIFY and UNREADABLE. QUIET runs leave nothing but a record.
# The check prompt is the instance's (prompts/check.txt): it names the
# agents a check may delegate to.

REPORT_PROMPT = """\
Scheduled check "{title}" (job {job_id}) reported the finding below. Relay \
it to the operator, who may reply here; do not re-run the check.

{finding}

Reply with the finding as written, then the line "{footer}". The engine has \
already notified the operator; send no notification yourself.
"""
# The verdict's notification level (scheduled-routines spec); QUIET never
# reaches report().
REPORT_LEVELS = {"notify": "action", "unreadable": "alert"}


def parse_verdict(text: str) -> tuple:
    first = (text.strip().splitlines() or [""])[0].split()
    word = first[0].upper() if first else ""
    if word not in VERDICTS:
        # A check that can't say QUIET plainly hasn't earned silence.
        return "notify", False
    stop = word == "NOTIFY" and len(first) > 1 and first[1].upper() == "STOP"
    return word.lower(), stop


def check_prompt(job_id: str, job: dict) -> str:
    return INSTANCE.prompt(
        "check",
        job_id=job_id,
        title=job["title"],
        task=job["task"],
        until=job["until"],
    )


def run_check_headless(job_id: str, job: dict) -> str:
    """Run one check and return its answer, verdict first.

    The timer's entry point names it; the run is an OpenCode run (design D10
    of delegation-on-opencode).
    """
    return run_check_opencode(job_id, job)


def run_check_opencode(job_id: str, job: dict) -> str:
    """The check as an OpenCode run of the orchestrator (design D10).

    D4's per-run config holds it to the check's tools and turn limit. It runs
    on the orchestrator's org accounts, in its provider order, failing over
    as a delegation does; the spend is ledgered as the orchestrator's. Any
    failure, a gate that is not live first among them, is UNREADABLE: a
    check that never ran has not earned silence.
    """
    roster = INSTANCE.roster
    agent_id, agent = brief.orchestrator_record()
    org = agent.get("org") or agent_id.rpartition("@")[2]
    tz = INSTANCE.timezone()
    now = datetime.now(tz)
    entries = ledger.read_months(LEDGER_PATH, now, now, tz)

    def check(provider: str, model: str) -> str | None:
        return ledger.check_budget(roster, entries, provider, model, now, tz)

    check = with_health(roster, check)

    try:
        binary = str(require_opencode_bin(INSTANCE))
        chosen = resolve_tier(
            roster, agent_id, agent, None, passes=budget_passes(check)
        )
        attempts = opencode_attempts(roster, agent_id, agent, chosen, check)
    except (InstanceError, DelegationError) as exc:
        return f"UNREADABLE\nThe check run could not start: {exc}"
    # The orchestrator wrote this prompt, not the operator: the run is marked
    # delegated, so no approval may be used.
    spec = RunSpec(
        prompt=check_prompt(job_id, job),
        cwd=INSTANCE_HOME,
        max_turns=CHECK_MAX_TURNS,
        tools=CHECK_TOOLS,
    )
    failed = []
    for resolution, provider, model, ran_on in attempts:
        account = account_dir(provider, org, ACCOUNTS_ROOT)
        config_file = prepare_account(
            account,
            INSTANCE_HOME,
            OPENCODE_PLUGIN_DIR,
            agent_provider_block(roster, provider),
            INSTANCE.shared_config(),
            INSTANCE.opencode_websearch(),
        )
        logger.info("Check %s runs on %s", job_id, ran_on)
        result = run_opencode(
            spec=spec,
            model=model,
            account=account,
            config_file=config_file,
            opencode_bin=binary,
            plugin_dir=OPENCODE_PLUGIN_DIR,
            delegated_env=DELEGATED_ENV,
        )
        if result.subtype not in NOT_REACHED_MODEL:
            record_spend(agent_id, org, provider, model, roster, result, resolution)
        if result.ok:
            return result.text
        said = error_summary(result)
        failed.append(f"{ran_on}: {result.subtype}" + (f" ({said})" if said else ""))
        if result.subtype not in RETRYABLE_PROVIDER_FAILURES:
            break
    return f"UNREADABLE\nThe check run failed: {'; '.join(failed)}."


def notify_finding(job_id: str, job: dict, finding: str, session_id: str) -> str:
    """Tell the operator a job has something to say; the run record's line.

    The engine sends this, not the model (self-notify D4). A check's finding
    may quote any org it delegated to, so it goes as pointers only; a
    routine's first line after the verdict is offered as the body, and the
    notifier keeps it only when the routine agent's org approves the channel.
    """
    verdict, _ = parse_verdict(finding)
    routine = job["kind"] == "routine"
    agent = job["agent"] if routine else brief.orchestrator_record()[0]
    body = ""
    if routine:
        rest = finding.strip().split("\n", 1)
        body = rest[1].strip().split("\n", 1)[0] if len(rest) > 1 else ""
    outcome = notify.notify(
        REPORT_LEVELS.get(verdict, "action"),
        kind=job["kind"], id=job_id, verdict=verdict.upper(), agent=agent,
        body=body, session=session_id, directory=INSTANCE_HOME,
    )  # fmt: skip
    logger.info("Job %s: notification %s", job_id, outcome.note)
    return outcome.note


def report(job_id: str, job: dict, finding: str, footer: str) -> str:
    """Open the operator's session for a finding, then notify; return its id.

    The notification's outcome lands in job["last_notified"]; the caller
    saves the job. A session that cannot open still notifies, without a
    link, before the error goes up.
    """
    prompt = REPORT_PROMPT.format(
        job_id=job_id, title=job["title"], finding=finding, footer=footer
    )
    try:
        session_id = brief.open_server_session(job_id, prompt)
    except brief.BriefError:
        note = notify_finding(job_id, job, finding, "")
        job["last_notified"] = f"{note}; the session did not open"
        raise
    job["last_notified"] = notify_finding(job_id, job, finding, session_id)
    return session_id


# --[ 4. routines ]-----------------------------------------------------------
#
# A routine is a delegated run of its own agent: the agent's tools, turn
# limit and gate, plus RETINUE_ROUTINE so routine-scoped grants apply. No
# orchestrator hop (design D1 of engine-routines-and-grants). The verdict
# rules and the phone delivery are the checks' own.


def run_routine(job_id: str, job: dict) -> str:
    prompt = INSTANCE.prompt(
        "routine",
        job_id=job_id,
        title=job["title"],
        task=job["task"],
    )
    try:
        answer = delegate(job["agent"], prompt, routine=job_id)
    except DelegationError as exc:
        # Turn limits, crashes and refusals land here: never a quiet week.
        return f"UNREADABLE\nThe routine run failed: {exc}"
    # delegate() leads with its attribution header; the verdict is next.
    return answer.split("\n", 1)[1] if "\n" in answer else ""


# --[ 5. commands ]-----------------------------------------------------------


def add(job_id: str, job: dict, today: date) -> datetime:
    """Validate, record and enable a job.

    Returns:
        The job's next run time (UTC).

    Raises:
        ScheduleError: a limit or the calendar refused the job.
    """
    jobs = load_jobs()
    run_times = next_run_times(job["calendar"], MAX_RUNS_PER_DAY + 1)
    if not run_times:
        raise ScheduleError(f"{job['calendar']!r} never runs again.")
    if job["kind"] == "check":
        validate_check(job_id, job, jobs, run_times, today)
    elif job["kind"] == "routine":
        validate_routine(job_id, job, jobs, run_times, today, INSTANCE.roster)
    jobs[job_id] = job | {"created": datetime.now(brief.TZ).isoformat()}
    save_jobs(jobs)
    install(job_id, job)
    return run_times[0]


def remove(job_id: str) -> None:
    jobs = load_jobs()
    if jobs.pop(job_id, None) is None:
        raise ScheduleError(f"No job {job_id}. Jobs: {', '.join(jobs) or 'none'}")
    uninstall(job_id)
    save_jobs(jobs)


def describe(jobs: dict) -> list:
    lines = []
    for job_id, job in jobs.items():
        upcoming = next_run_times(job["calendar"], 1)
        next_run = (
            upcoming[0].astimezone(brief.TZ).strftime("%a %d %b %H:%M")
            if upcoming
            else "never"
        )
        until = job.get("until", "no expiry")
        last = job.get("last_outcome", "not run yet")
        kind = f"routine, {job['agent']}" if job["kind"] == "routine" else job["kind"]
        lines.append(
            f"{job_id} ({kind}) {job['calendar']} | next {next_run} | "
            f"until {until} | last {last}"
        )
    return lines


def run(job_id: str, now: datetime) -> None:
    """Timer entry: run one job once."""
    jobs = load_jobs()
    job = jobs.get(job_id)
    if job is None:
        raise ScheduleError(f"No job {job_id}; its timer is stale.")
    if is_expired(job, now.astimezone(brief.TZ).date()):
        logger.info("Job %s expired on %s; removing", job_id, job["until"])
        remove(job_id)
        return
    if job["kind"] == "brief":
        brief.start(now)
        return

    check_provider_env()
    if job["kind"] == "routine":
        finding = run_routine(job_id, job)
    else:
        finding = run_check_headless(job_id, job)
    verdict, stop = parse_verdict(finding)
    # Only the operator removes a routine; a STOP from its agent is ignored.
    stop = stop and job["kind"] == "check"
    # doctor.py reads the streak: a check that can't read its source for
    # days is a broken connector, not a quiet one.
    streak = job.get("unreadable_streak", 0) + 1 if verdict == "unreadable" else 0
    job.update(last_run=now.isoformat(), last_outcome=verdict, unreadable_streak=streak)
    save_jobs(jobs)
    logger.info("Job %s: %s%s", job_id, verdict, " (stop)" if stop else "")
    if verdict == "quiet":
        return
    if stop:
        footer = "Check finished: condition met, job removed."
    else:
        noun = "Routine" if job["kind"] == "routine" else "Check"
        until = f"until {job['until']}" if "until" in job else "with no expiry"
        footer = f"{noun} {job_id} stays scheduled {until}."
    try:
        report(job_id, job, finding, footer)
    finally:
        save_jobs(jobs)  # report() wrote whether the notification went out
    if stop:
        remove(job_id)


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    now = datetime.now(brief.TZ)
    try:
        if len(argv) == 6 and argv[0] == "add":
            job_id, calendar, title, task, until = argv[1:]
            job = {
                "kind": "check",
                "calendar": calendar,
                "title": title,
                "task": task,
                "until": until,
            }
            first = add(job_id, job, now.date())
            logger.info(
                "Added %s; next run %s, until %s",
                job_id,
                first.astimezone(brief.TZ).strftime("%a %d %b %H:%M"),
                until,
            )
            if doctor.post_check(["schedule"]) == doctor.RED_EXIT:
                return 1
        elif len(argv) in (6, 7) and argv[0] == "add-routine":
            job_id, agent, calendar, title, task = argv[1:6]
            job = {
                "kind": "routine",
                "agent": agent,
                "calendar": calendar,
                "title": title,
                "task": task,
            }
            if len(argv) == 7:
                job["until"] = argv[6]
            first = add(job_id, job, now.date())
            logger.info(
                "Added routine %s for %s; next run %s, %s",
                job_id,
                agent,
                first.astimezone(brief.TZ).strftime("%a %d %b %H:%M"),
                f"until {job['until']}" if "until" in job else "no expiry",
            )
            if doctor.post_check(["schedule"]) == doctor.RED_EXIT:
                return 1
        elif argv == ["add-brief"]:
            job = {
                "kind": "brief",
                "calendar": BRIEF_CALENDAR,
                "title": "Morning brief",
            }
            first = add(BRIEF_ID, job, now.date())
            logger.info("Added %s; next run %s", BRIEF_ID, first.astimezone(brief.TZ))
            if doctor.post_check(["schedule"]) == doctor.RED_EXIT:
                return 1
        elif argv == ["rerender"]:
            logger.info("Re-rendered units for: %s", ", ".join(rerender()) or "no jobs")
        elif argv == ["list"]:
            sys.stdout.write("\n".join(describe(load_jobs())) or "No jobs.")
            sys.stdout.write("\n")
        elif len(argv) == 2 and argv[0] == "remove":
            remove(argv[1])
            logger.info("Removed %s", argv[1])
        elif len(argv) == 2 and argv[0] == "run":
            run(argv[1], now)
        else:
            logger.error(__doc__)
            return 2
    except (ScheduleError, DelegationError, brief.BriefError, ValueError) as exc:
        logger.error("%s", exc)
        return 1
    except subprocess.CalledProcessError as exc:
        logger.error("systemctl failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
