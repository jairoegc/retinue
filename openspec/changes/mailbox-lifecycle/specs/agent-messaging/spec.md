# Spec Delta

## ADDED Requirements

### Requirement: A report needs no question and wakes no one
A `report` SHALL be a message that expects no reply. It SHALL be stored, shown in the recipient's unread count and readable through the inbox tool, and SHALL need no open question or blocker. It SHALL start no turn, open no session and spend no wake, in any delivery mode. A `report` SHALL NOT be resolved or left unresolved: it never counts as something outstanding.

#### Scenario: A finished piece of work is reported
- **WHEN** an agent posts a `report` to the agent that asked, on a thread with no open question
- **THEN** the post is stored, the recipient's next step shows it in the unread count, and no turn starts and no wake is spent

#### Scenario: A report to an agent with no session
- **WHEN** a `report` is posted to an agent with no live session
- **THEN** no session is opened, and the message waits unread in the inbox

### Requirement: A settled thread closes by itself, silently
A thread SHALL be settled when it holds no unresolved `question` or `blocker` (an `escalation` reaches the orchestrator on its own and is never outstanding) and its last message is older than six hours. A settled thread SHALL be closed with the reason `settled`, with no escalation. Further posts in a closed thread SHALL be refused with the reason, as for any closed thread. The instance MAY change the quiet period under its `mailbox` key as `settled_hours`; an org override there MAY only lower it.

#### Scenario: Work ends with a report
- **WHEN** a thread's last message is a `report` and six hours pass with nothing unresolved
- **THEN** the thread closes as `settled` and the orchestrator receives nothing

#### Scenario: A question is still open
- **WHEN** a thread holds an unresolved `question` and six hours pass
- **THEN** the thread stays open until its deadline

### Requirement: The operator can close and sweep threads
The engine SHALL give the operator, from the command line, `close <thread> --reason <text>` to close one thread, and `sweep` to apply the closing and expiry rules to the whole store at once, with `--dry-run` listing what it would change and changing nothing. A sweep or a close SHALL leave every message readable. Both SHALL be refused to any agent session and any headless run.

#### Scenario: Discard the backlog
- **WHEN** the operator runs `sweep` over 56 threads open past their deadline, 50 of them with nothing unresolved
- **THEN** all 56 close, the reason of each is recorded, no escalation is posted for the 50, and the 6 with something unresolved are named in one report to the operator

#### Scenario: Dry run
- **WHEN** the operator runs `sweep --dry-run`
- **THEN** the threads and tasks it would change are listed, and the store is unchanged

#### Scenario: An agent tries to close a thread
- **WHEN** an agent session or a headless run calls `close` or `sweep`
- **THEN** it is refused and nothing changes

### Requirement: The delivery tick sweeps
Each delivery tick SHALL apply the closing rules to threads past their deadline or settled, and the expiry rule of `task-requests`, so closed threads do not wait for a post to be noticed.

#### Scenario: A deadline passes in silence
- **WHEN** a thread's deadline passes and nobody posts again
- **THEN** within one delivery tick it is closed, and it no longer shows as open

## MODIFIED Requirements

### Requirement: A message records its identity, kind and states
Each message SHALL hold a stable id; a thread id (a post without one starts
a thread); the sender's agent id and session, taken from the runtime (the
calling session's folder, or a headless run's own agent), never from the
text; the recipient agent id; a kind (`question`, `answer`, `blocker`,
`escalation` or `report`); for an `answer`, the question it answers; and the
times posted, delivered, read and resolved, each recorded separately.

#### Scenario: Sender identity cannot be forged
- **WHEN** a session posts a message whose text says it is from another
  agent or from the operator
- **THEN** the stored sender is the posting session's agent, and the text
  is stored as written

### Requirement: An exhausted thread closes and escalates
When any limit is reached the thread SHALL close: further posts in it SHALL
be refused with the reason. When it closes holding an unresolved `question`
or `blocker`, the engine SHALL post one `escalation` to the
orchestrator naming the thread, its participants, the limit reached and the
unresolved messages. When nothing is unresolved, the thread SHALL close
silently with the limit as its reason.

#### Scenario: Budget exhaustion
- **WHEN** two agents keep exchanging messages until a thread's message
  limit is reached while a question is unresolved
- **THEN** the next post is refused, the thread is closed, and the orchestrator's
  inbox holds one escalation that names the thread, the limit and the question

#### Scenario: Budget exhaustion with everything answered
- **WHEN** a thread reaches its wake limit and every question in it is resolved
- **THEN** the thread closes with the limit as its reason and the orchestrator's
  inbox is unchanged

### Requirement: Headless runs may post, and their posts are delivered like any other
A delegated run or a scheduled routine SHALL be able to post an `answer`,
`blocker`, `escalation` or `report` through the engine's command line, with
its own agent as the sender. Each post SHALL be delivered by the recipient's
mode, as a session's post is: it wakes an `accept` session (a `report` does
not), and it opens a session when the recipient has none (a `report` does
not). A headless run SHALL NOT read another agent's inbox or wait on a
thread.

#### Scenario: A routine reports a result
- **WHEN** a routine posts an answer to a question in a thread, and the
  asker's live session is in `accept`
- **THEN** the answer is stored, the question is resolved, and the asker's
  session gets a queued turn for it

#### Scenario: A routine posts a report
- **WHEN** a routine posts a `report` to an agent in `accept`
- **THEN** the report is stored and counted unread, and no turn is queued
