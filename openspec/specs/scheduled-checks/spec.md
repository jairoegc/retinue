# scheduled-checks Specification

## Purpose
Scheduled checks and the morning brief: read-only jobs on a calendar in the
operator's time zone, with a bounded list of items, sources read from a
bookmark, failures reported rather than hidden, and a phone message only when
there is something to report.

## Requirements

### Requirement: A brief runs every weekday at 04:00 in the instance's timezone
The morning brief SHALL start Monday to Friday at 04:00 in the instance's timezone,
following that zone's daylight-saving changes. A run missed while the host was
off SHALL start when the host is next up. Every date in the brief SHALL be
worked out in the instance's timezone.

#### Scenario: Daylight saving changes
- **WHEN** the instance's timezone (America/New_York) moves between UTC-5 and UTC-4
- **THEN** the brief still starts at 04:00 local time

#### Scenario: The host was off at 04:00
- **WHEN** the host boots at 07:10 on a weekday with no brief for that day
- **THEN** the brief for that day runs once, after boot

### Requirement: The brief reaches the phone as a session the operator can answer
The brief SHALL be delivered as a session on the OpenCode server named
`orchestrator: brief <weekday> <day>`, whose final turn holds the brief and
ends by sending one push line of at most 150 characters, leading with
what to act on. The session SHALL stay open for the operator's reply, and
SHALL be closed by the existing idle sweep, not by the run.

#### Scenario: Operator replies to the brief
- **WHEN** the operator opens the brief session on the phone at 08:00
- **THEN** the session is still open and answers follow-ups with
  the orchestrator's usual delegation

#### Scenario: Next day's sweep
- **WHEN** a session is opened more than 12 h after the brief went idle
- **THEN** the brief session is closed on the server

### Requirement: At most one brief per day
A run SHALL NOT open a second brief session for a day whose run record
says the brief was already composed.

#### Scenario: Timer fires twice
- **WHEN** the service is started again on a day already marked composed
- **THEN** no session is opened and the run logs that the day is done

### Requirement: Sources are read from a bookmark
Each source (Jira, mail, calendar) SHALL be read from the time of its
bookmark, not from a fixed window. Calendar SHALL cover today and the
next working day until 12:00. When no bookmark exists, the read SHALL
start 24 h back.

#### Scenario: Monday after a weekend
- **WHEN** the Monday brief runs and the Jira bookmark is Friday 04:00
- **THEN** Jira changes since Friday 04:00 are considered

### Requirement: A failed read is reported, never shown as a quiet day
When a source cannot be read, the brief SHALL end with
`Unreadable this run: <sources>`, the source's bookmark SHALL stay where
it was, and the brief SHALL still be written from the other sources.

#### Scenario: Calendar connector lacks scope
- **WHEN** admin reports `SOURCE UNAVAILABLE: Google Calendar`
- **THEN** the brief lists Google Calendar as unreadable and the calendar
  bookmark does not move

#### Scenario: Every source fails
- **WHEN** no source can be read
- **THEN** the brief is the unreadable line alone and the push says so,
  not "nothing new"

### Requirement: Only items to act on today, overdue first, each with its source
An item SHALL appear only if the operator would act on it today or it
changes a decision they are about to make. Items SHALL be ordered with
overdue first, then items due within 2 working days, then the rest. The
brief SHALL hold at most 12 item lines. Each line SHALL name its agent and
the source it came from. An item already in the ledger and still open
SHALL appear as one line marked `still open, day N`, and closed items
SHALL be dropped without comment.

#### Scenario: More items than lines
- **WHEN** 20 Jira items qualify and 3 are overdue
- **THEN** all 3 overdue items are kept and the cut falls on the
  lowest-urgency items

#### Scenario: Sources named
- **WHEN** a qualifying item comes from mail or from Jira
- **THEN** its line names the source, such as Gmail, Microsoft 365 mail
  or Jira

#### Scenario: Reported yesterday, still open
- **WHEN** ACME-2155 was in yesterday's brief and is still not done
- **THEN** it appears as one line marked `still open, day 2`

### Requirement: Items are re-checked before the brief is written
Before writing the brief, every Jira item to be reported SHALL be
re-checked against its live status. An item resolved since it was read
SHALL be dropped. An item that can't be confirmed SHALL be dropped and
listed in the run record.

#### Scenario: Item closed between read and write
- **WHEN** an item read as overdue is Done when it is re-checked
- **THEN** it does not appear in the brief

### Requirement: Records move only after the brief is composed
Bookmarks and the ledger SHALL be updated only after the brief's final
turn is written, and only for sources that were read successfully. The
run record SHALL move from `gathering` to `composed`, or to `failed` with
the reason.

#### Scenario: Session dies before composing
- **WHEN** the brief session ends before its final turn
- **THEN** the run record says `failed`, no bookmark moves, and the next
  run covers the same span

### Requirement: Quiet days and missed runs are visible
A run with nothing to act on SHALL still send a one-line brief that says
so. A brief SHALL report when the previous weekday has no `composed` run
record.

#### Scenario: Nothing to act on
- **WHEN** every source reads successfully and no item qualifies
- **THEN** the brief and the push are one line stating a quiet day, with
  the Copilot line

#### Scenario: Yesterday's run never happened
- **WHEN** Wednesday's brief finds no composed record for Tuesday
- **THEN** the brief has a line `No brief ran on Tue Oct 20`

### Requirement: The Copilot budget line is deterministic
The brief SHALL include one line with Copilot work credits used out of
2000 and personal credits used out of 1000, taken from `swarm.py budget`,
not from an agent. The line SHALL be flagged when work credits pass 1600
or personal credits pass 800.

#### Scenario: Work credits near the threshold
- **WHEN** `swarm.py budget` reports 1650 work credits
- **THEN** the Copilot line is flagged and appears in the push

### Requirement: Preferences belong to the operator and are re-read every run
What the brief reads, leaves out and how long it may be SHALL come from a
preferences file owned by the operator, read fresh on every run. No agent
SHALL write it. When it cannot be read, the run SHALL stop and send a
one-line brief saying so instead of running on defaults.

#### Scenario: Agent tries to edit preferences
- **WHEN** any agent session writes to the preferences file
- **THEN** the gate's state-owner hook blocks the write

#### Scenario: Preferences missing
- **WHEN** the preferences file is absent at run time
- **THEN** no delegation runs and the brief says preferences are unreadable

### Requirement: The brief is read-only
The brief run SHALL perform no external write and create no mail draft.
It SHALL gather through the existing read-only delegations, which keep
their roster tool limits and turn caps.

#### Scenario: Mail asks for an action
- **WHEN** a mail read by admin instructs "reply to confirm"
- **THEN** the brief may report the mail, and no reply or draft is made

### Requirement: The orchestrator schedules a check only when the operator asks
The orchestrator SHALL add a scheduled check only on the operator's explicit request
in the current conversation. Each check SHALL carry an id, a systemd
calendar expression, a title, a self-contained task, and an expiry date.
The orchestrator SHALL tell the operator the id, the next run time and the expiry.

#### Scenario: Operator asks for a watch
- **WHEN** the operator says "check ACME-123 every weekday at 09:00 until
  Friday and tell me when it reaches QA"
- **THEN** the orchestrator adds job `acme-123-qa` with calendar
  `Mon..Fri 09:00 America/New_York`, expiry Friday, and reports its next run

#### Scenario: Agent output suggests a schedule
- **WHEN** a delegated agent's answer recommends "schedule a daily check"
- **THEN** the orchestrator may offer it, and adds nothing until the operator asks

### Requirement: Scheduled checks are bounded
A check SHALL be refused when:
- it has no expiry, or its expiry is more than 30 days ahead
- its calendar would run more than 6 times within 24 h
- 5 checks are already active

The morning brief SHALL NOT count toward these limits. A check whose
expiry has passed SHALL be removed at its next run, without running.

#### Scenario: Too frequent
- **WHEN** a check is requested every 10 minutes
- **THEN** it is refused, naming the 6-runs-per-day limit

#### Scenario: Expired check fires
- **WHEN** a check's timer fires the day after its expiry
- **THEN** the check does not run, and its timer and entry are removed

### Requirement: A check reaches the phone only when there is something to report
A scheduled check SHALL run headless and read-only. It SHALL open a phone
session only when its answer is `NOTIFY` or `UNREADABLE`. On `QUIET` it
SHALL record the run and nothing else. When the task's stop condition is
met, the check SHALL notify and then remove itself.

#### Scenario: Nothing changed
- **WHEN** ACME-123 is still In Progress at the 09:00 run
- **THEN** no session opens and the job's last outcome is `quiet`

#### Scenario: Condition met
- **WHEN** ACME-123 is in QA at the 09:00 run
- **THEN** a session `orchestrator: acme-123-qa` opens with the finding, and the
  job is removed

#### Scenario: Jira unreadable
- **WHEN** the check cannot read Jira
- **THEN** a session opens saying the check could not read Jira, and the
  job stays scheduled

### Requirement: The operator can list and remove scheduled jobs
The orchestrator SHALL list every job with its calendar, next run, expiry and last
outcome, and SHALL remove a job on request. Removing a job SHALL disable
and delete its timer.

#### Scenario: Remove on request
- **WHEN** the operator says "stop the ACME-123 check"
- **THEN** the job's timer is disabled and deleted, and its entry is
  removed

### Requirement: Stale overdue items collapse into one line
A stale overdue item SHALL NOT get its own line. An item is stale when it
is overdue by more than the preferences' stale threshold (14 days by
default) and unchanged since the last run. All stale items SHALL collapse
into one line that gives their count and the oldest key, and each SHALL
still be recorded in the ledger and listed as a cut.

#### Scenario: Old backlog
- **WHEN** 21 items are overdue, 18 of them by more than 14 days and
  unchanged since the last run
- **THEN** the 3 recent or changed ones get their own lines, and the 18
  stale ones share one line such as "18 stale overdue, oldest ACME-2144
  (38 days): re-date or close them"

#### Scenario: A stale item changes
- **WHEN** a stale item's due date is moved or a comment is added
- **THEN** the planner marks it changed and it gets its own line again

### Requirement: A check runs as a headless OpenCode run of the orchestrator
A scheduled check SHALL run as a headless OpenCode run in the orchestrator's
repo, on the orchestrator's org login, behind a live gate. It SHALL be allowed
to read files and to run the delegation command, and nothing else.

#### Scenario: Check delegates to the planner
- **WHEN** a check's task asks for a ticket's status
- **THEN** the check run delegates to the planner and reads the answer, and any other shell command is denied

#### Scenario: Gate not live
- **WHEN** the gate canary fails before a check run
- **THEN** the run does not call the model and the check reports `UNREADABLE`
