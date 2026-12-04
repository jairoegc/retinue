# scheduled-routines Specification

## Purpose
Run a named roster agent on a recurring schedule, with its own tools, so
recurring work the operator asked for happens without anyone remembering
to ask.

## Requirements

### Requirement: A routine is added only on the operator's request
The orchestrator SHALL add a routine only when the operator asks for it in
conversation. A routine SHALL name one agent from the roster, a systemd
calendar expression with a time zone, a title and a self-contained task. An
agent's suggestion to schedule something SHALL NOT be treated as a request.
After adding a routine, the orchestrator SHALL tell the operator its id, its
agent, its next run and its expiry, or "no expiry".

#### Scenario: Operator asks for a weekly routine
- **WHEN** the operator asks for the expense report to run every Monday at
  08:40 in the instance's timezone
- **THEN** a routine for `admin@agents` is added with calendar
  `Mon 08:40 America/New_York`, and the orchestrator reports the id, the
  next Monday's run and "no expiry"

#### Scenario: Agent not in the roster
- **WHEN** the operator asks for a routine on an agent the roster doesn't
  list
- **THEN** nothing is added, and the orchestrator names the agents that are
  valid

### Requirement: A routine's expiry is optional and its frequency is capped
A routine SHALL accept any calendar expression and either no expiry or any
future expiry date. A routine SHALL be refused if its calendar runs more
than 6 times in any 24 h. Routines SHALL NOT count toward the cap on active
checks. Checks SHALL keep their own limits unchanged.

#### Scenario: No expiry
- **WHEN** a routine is added without an expiry
- **THEN** it is accepted and runs until the operator removes it

#### Scenario: Calendar typo
- **WHEN** a routine is added with calendar `*:*` (every minute)
- **THEN** it is refused with the reason, and nothing is scheduled

#### Scenario: Check limits stand
- **WHEN** a check is added with an expiry 60 days ahead
- **THEN** it is still refused

### Requirement: A routine runs as its agent, with that agent's tools and the gate
A routine run SHALL be a delegated run of its agent: the agent's roster
tools, the agent's turn limit, and every gate hook installed in the agent's
repo. A routine run SHALL NOT record or use an operator approval. A routine
run SHALL be logged as a delegation.

#### Scenario: Write outside the agent's grants
- **WHEN** a routine run tries to write a file that no grant covers
- **THEN** the write is denied and the run continues without it, since no
  approval can be used in a routine run

#### Scenario: External send
- **WHEN** a routine run tries to send a mail
- **THEN** the gate blocks it exactly as it would in any delegated run

### Requirement: A routine reaches the phone only when it has something to say
A routine's reply SHALL start with a verdict: `NOTIFY`, `QUIET` or
`UNREADABLE`. `QUIET` SHALL leave only a run record. `NOTIFY` and
`UNREADABLE` SHALL open a background session for the operator, which relays
the reply and sends one push line. A reply without a valid verdict SHALL be
treated as `NOTIFY`. A run that crashes, times out or exceeds its turn limit
SHALL be reported as `UNREADABLE`.

#### Scenario: Week with no new receipts
- **WHEN** the expense-report routine finds no new receipts
- **THEN** it answers `QUIET`, and nothing reaches the phone

#### Scenario: New receipts processed
- **WHEN** the routine processes two new receipts and refreshes the draft
- **THEN** it answers `NOTIFY` with a summary, and the operator gets a
  session and a push line

#### Scenario: Run hit its turn limit
- **WHEN** the agent stops at its turn limit without a final reply
- **THEN** the operator is notified that the routine failed, with the reason

### Requirement: Routines are listed and removed like other jobs
Listing jobs SHALL show each routine with its agent, calendar, next run,
expiry or "no expiry", and last outcome. Removing a routine SHALL stop its
timer and delete its record. The doctor SHALL report a routine whose last 3
runs were `UNREADABLE`.

#### Scenario: Operator stops a routine
- **WHEN** the operator asks to stop the expense-report routine
- **THEN** its timer is removed, and it no longer appears in the list
