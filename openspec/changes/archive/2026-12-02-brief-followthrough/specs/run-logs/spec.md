## ADDED Requirements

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
