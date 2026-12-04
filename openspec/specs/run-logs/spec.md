# run-logs Specification

## Purpose
Who each run-log row belongs to, and how the spend ledger and the delegation
log are stored and read: roster ids only, monthly files, one history fix.

## Requirements

### Requirement: A run-log row names its agent by roster id
Every row written to the spend ledger or the delegation log SHALL carry, in
its `agent` field, an agent id listed in the roster, or no agent at all. A
writer SHALL NOT derive the agent from a session's title or display name, and
SHALL NOT write a persona name or a persona label in any field.

#### Scenario: A summoned session with a persona title spends
- **WHEN** a summoned session titled with its persona label spends on a paid
  provider
- **THEN** the ledger row's `agent` is the roster id the summon recorded

#### Scenario: A delegation
- **WHEN** an agent is delegated to
- **THEN** its ledger row and its delegation-log row carry the same roster id

#### Scenario: A writer is handed a persona label
- **WHEN** a writer is asked to log a row whose agent is not a roster id
- **THEN** the row is written as unattributed, the label is not written, and
  a warning is logged without the label

### Requirement: The registry records the agent behind each session
A registry line for a session the engine opened SHALL record the target's
roster id and org next to its display name. A session opened on a folder that
is not a roster agent SHALL record the org of that folder and no agent.

#### Scenario: Summoning a roster agent
- **WHEN** a roster agent is summoned on the server
- **THEN** its registry line holds the roster id and the org, and the display
  name is not used to find either

#### Scenario: Summoning a plain folder
- **WHEN** a folder under the repo root that is no roster agent is summoned
- **THEN** its registry line holds that folder's org and an empty agent

### Requirement: Spend nobody can attribute is kept and marked
When a session's spend has no registry line, the recorder SHALL attribute it
by the session's folder: to the roster agent whose home holds the folder,
else to the folder's org with no agent. A row with no agent SHALL be written
with `unattributed: true` and still count toward its provider's monthly
total.

#### Scenario: A session opened by hand in an agent's home
- **WHEN** the operator opens a session by hand in a roster agent's home and
  it spends
- **THEN** the row carries that agent's roster id

#### Scenario: A session in no agent's home
- **WHEN** a session in a folder that is no agent's home spends
- **THEN** the row carries the folder's org, no agent and
  `unattributed: true`, and the month's provider total includes it

### Requirement: Run logs are written per month and read as one
The spend ledger and the delegation log SHALL be written one file per
calendar month in the instance's time zone, chosen by the row's own time.
Every reader SHALL read the months its question spans, including a legacy
single file while one exists, and SHALL give the same answer as one file
would.

#### Scenario: Month report after a rollover
- **WHEN** the month changes and a run is delegated
- **THEN** its row goes to the new month's file, and the monthly limit sees
  only the new month's spend

#### Scenario: A window across two months
- **WHEN** a report asks for the last 14 days on the 5th of a month
- **THEN** it reads this month's and last month's files and counts every row
  once

#### Scenario: A legacy file is still there
- **WHEN** the single pre-rollover file exists next to monthly files
- **THEN** readers include its rows and nothing is counted twice

### Requirement: Old rows are fixed once, with a dry run
A one-off migration SHALL rewrite the ledger, the delegation log and the
registry so that every agent field holds a roster id or is marked
unattributed, and SHALL split the logs into monthly files. Its dry run SHALL
change nothing and print only counts per old and new agent id. Its apply
SHALL keep a backup, SHALL be idempotent, and SHALL hold the spend recorder
still while it rewrites.

#### Scenario: Dry run
- **WHEN** the operator runs the plan step
- **THEN** it prints, per file, how many rows map from each old id to each
  roster id and how many stay unattributed, and writes nothing

#### Scenario: A pre-rename id
- **WHEN** a delegation-log row names an id from before the role-ids rename
- **THEN** the migration maps it with the saved role-ids plan

#### Scenario: Second apply
- **WHEN** apply runs again after a success
- **THEN** it finds nothing to change and reports zero rewritten rows

#### Scenario: A label nobody can map
- **WHEN** a row's agent maps to no roster id
- **THEN** the row is rewritten as unattributed, keeping its org, and the
  plan counts it

### Requirement: Ledger rows carry the task they served
A ledger row SHALL carry a task when one is known, in this order: the
delegation's `--task`; the task inherited from the session that started
the delegation; for a session opened for mail, the one open task of that
thread; for a spawn with a reply thread, the one task of that thread. A
thread with no task or several tasks SHALL leave the row untagged.

#### Scenario: A session opened for a task request
- **WHEN** a task request opens a session for its owner and that session
  spends on a priced provider
- **THEN** its ledger rows carry that task

#### Scenario: An ambiguous thread
- **WHEN** a session opened for mail on a thread holding two open tasks
  spends
- **THEN** its rows carry no task

### Requirement: Cost per task is reported
`ledger.py task-cost [month]` SHALL print, per task, the priced cost,
number of activations, agents and providers, highest cost first, and one
line for spend with no task. The usage report SHALL include the same
lines.

#### Scenario: The month's task costs
- **WHEN** the operator runs `ledger.py task-cost`
- **THEN** each tagged task appears once with its total, and untagged
  spend appears as its own line
