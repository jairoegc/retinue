# Spec Delta

## ADDED Requirements

### Requirement: The owner's post on the thread starts the task
When the owner of a task in `requested` posts a message on the task's thread other than a rejection, the task SHALL move to `in_progress`. An explicit `reject` SHALL still move it to `rejected`. The move SHALL NOT authorise any work, and SHALL NOT change a task already in another state.

#### Scenario: The owner answers instead of accepting
- **WHEN** the owner of a `requested` task answers the request in its thread
- **THEN** the task is `in_progress` and its owner and requester are unchanged

#### Scenario: A requester's follow-up
- **WHEN** the requester posts again on the thread of a `requested` task
- **THEN** the task stays `requested`

### Requirement: Idle tasks expire
A task open in `requested`, `accepted` or `in_progress`, with no message on its thread and no transition for 14 days, SHALL be cancelled with the reason `expired`, by the sweep on the delivery tick or by the operator's `sweep`. The instance MAY change the period under its `mailbox` key as `task_idle_days`; an org override there MAY only lower it. An expired task SHALL stay readable, and the owner calling any action on it SHALL be refused with "task-N is cancelled (expired)".

#### Scenario: A forgotten request
- **WHEN** a task has been `requested` for 15 days with no message on its thread
- **THEN** it is `cancelled` with the reason `expired`

#### Scenario: Activity keeps it alive
- **WHEN** a task has been open for 20 days but its thread had a message 3 days ago
- **THEN** the task is not expired

## MODIFIED Requirements

### Requirement: Stale tasks are reported
The doctor's mailbox area SHALL warn about each task open past its
deadline and each task `requested` for more than seven days that the sweep
has not yet expired, naming the task, its owner and its age. It SHALL list
threads open with an unresolved message, and SHALL NOT list threads the
sweep would close. It SHALL never change a task or a thread.

#### Scenario: A forgotten request
- **WHEN** a task has been `requested` for eight days
- **THEN** the doctor's mailbox area is amber and names the task and owner

#### Scenario: A finished thread past its deadline
- **WHEN** a thread is past its deadline with nothing unresolved
- **THEN** the doctor does not list it
