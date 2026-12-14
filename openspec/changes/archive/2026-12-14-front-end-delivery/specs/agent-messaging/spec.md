## ADDED Requirements

### Requirement: Unrelated mail gets its own session
A message whose thread has no live session taking part SHALL go to the
recipient's live mail session, which is a session opened for mail. When none is
live, the engine SHALL open one under the rules for a recipient with no live
session. It SHALL NOT start a turn in any other session of that agent.

#### Scenario: Mail while the operator works on something else
- **WHEN** an agent's only live session is a thread about another topic, and a
  question arrives in a new mail thread
- **THEN** a mail session opens with the question, and the topic thread gets
  no turn

#### Scenario: A burst of unrelated mail
- **WHEN** five messages in five threads arrive for an agent with no mail
  session
- **THEN** one mail session opens and receives all five

## MODIFIED Requirements

### Requirement: Delivery across a recipient's sessions
A `refuse` session SHALL be shown nothing. With several live sessions, the
count SHALL show in each `hold` or `accept` session, and a wake SHALL go only
to the most recently active `accept` session taking part in the message's
thread: one that posted in it, or was spawned, opened or woken for it. When
every live session refuses, the post SHALL be refused and the sender told. When
the recipient has no live session, a session SHALL be opened for it (see "A
recipient with no live session gets one").

#### Scenario: Every session refuses
- **WHEN** an agent posts to a recipient whose only live session is in
  `refuse`
- **THEN** nothing is stored and the sender is told the recipient refuses

#### Scenario: Two sessions of one agent
- **WHEN** an answer reaches an agent with one `hold` and two `accept`
  sessions, and the less recently active `accept` session asked the question
- **THEN** all three show the count and only the session that asked gets a
  turn

#### Scenario: Only held sessions
- **WHEN** a message reaches an agent whose only live session is in `hold`
- **THEN** that session shows the count, no turn starts, and no session is
  opened

### Requirement: An exhausted thread closes and escalates
When any limit is reached the thread SHALL close: further posts in it SHALL
be refused with the reason. When it closes holding an unresolved `question`
or `blocker`, the engine SHALL post one `escalation` to the
orchestrator naming the thread, its participants, the limit reached and the
unresolved messages. Threads closed by the same delivery tick SHALL share one
escalation. When nothing is unresolved, the thread SHALL close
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

#### Scenario: Several threads pass their deadline together
- **WHEN** one tick closes 16 threads with unresolved messages
- **THEN** the orchestrator's inbox holds one escalation listing all 16, and
  the operator gets one notification

### Requirement: Agents can escalate to the orchestrator
Any agent session, and any headless run, SHALL be able to post an
`escalation` or `blocker` to the orchestrator. The post SHALL land in the
orchestrator's inbox under the same delivery rules. It SHALL start a turn in the
orchestrator session taking part in the thread, or else in its mail session.
The orchestrator SHALL report each escalation to the operator,
attributed to its sender, and SHALL NOT answer it on the operator's behalf.
When the post is stored, the engine SHALL notify the operator at `alert`
level for an escalation and `action` for a blocker, with the kind, the sender
and the thread id, and no message text unless the sender's org approves the
channel for that class.

#### Scenario: A worker reports a blocker
- **WHEN** a developer agent posts a blocker in a thread that an orchestrator
  session in `accept` takes part in
- **THEN** that session gets a queued turn naming the blocker and its sender,
  and the operator gets an `action` notification

#### Scenario: The operator kept the orchestrator on hold
- **WHEN** the same blocker arrives while the orchestrator's live session is
  in `hold`
- **THEN** no turn starts, the orchestrator's next step shows one unread
  blocker, and the operator still gets the notification
