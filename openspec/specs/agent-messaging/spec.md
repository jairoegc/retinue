# agent-messaging Specification

## Purpose

Durable messages between roster agents on the OpenCode server: questions,
answers, blockers and escalations in threads, delivered by a policy the
operator sets per session, bounded by budgets, and never a source of
authority.

## Requirements

### Requirement: Every message is stored before it is delivered
A post SHALL be stored durably before any delivery is attempted. A post the
store cannot write SHALL fail and tell the sender, and SHALL NOT be
delivered. Stored messages, their states and the threads' budgets SHALL
survive a restart of the server and of the machine.

#### Scenario: Restart with unread messages
- **WHEN** the server restarts while a message is stored and unread
- **THEN** after the restart the message is still unread, and the
  recipient's next session step shows it in the unread count

#### Scenario: The store cannot be written
- **WHEN** a post arrives and the store cannot be written
- **THEN** the sender is told it failed and no session sees it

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

### Requirement: Messages are addressed to an agent in the sender's org
A message SHALL be addressed to an agent, named in any form `agent-addressing`
accepts: a roster agent, or the implicit agent of a repo under an org folder.
The recipient SHALL be in the same org as the sender, with three exceptions:
any agent MAY post an `escalation` or `blocker` to the orchestrator; an answer
MAY go back to whoever asked; and the orchestrator MAY post to any agent.
There SHALL be no broadcast.

#### Scenario: Cross-org post
- **WHEN** an Acme agent posts to a Globex agent
- **THEN** nothing is stored and the reason names the org rule

#### Scenario: Escalation from any org
- **WHEN** a Globex agent posts an escalation to the orchestrator
- **THEN** it is stored in the orchestrator's inbox

#### Scenario: The orchestrator asks across orgs
- **WHEN** the orchestrator posts a question to an Acme agent and that agent answers
- **THEN** both are stored in one thread, and the question is resolved

#### Scenario: Mail to an unrecruited repo
- **WHEN** planner@acme posts a question to `shared-utils`, a repo under
  the Acme folder that the roster does not list
- **THEN** it is stored for `shared-utils@acme`

#### Scenario: Refused post
- **WHEN** a post is to an unknown agent, to an agent of another org, or to
  the sender itself
- **THEN** it SHALL be refused with the reason

### Requirement: A thread belongs to the recipient's org
A new thread SHALL be filed under the recipient's org and carry that org's
budgets, even when the orchestrator starts it across orgs.

#### Scenario: A cross-org question is filed with its recipient
- **WHEN** the orchestrator asks an Acme agent a question
- **THEN** the thread is filed under Acme and uses Acme's budgets

### Requirement: Only the operator sets a session's delivery mode
Each live session SHALL have a delivery mode: `hold`, `accept` or `refuse`.
Every session SHALL start at `accept`, the orchestrator's included. The mode
SHALL change only through the operator's own prompt in that session (`inbox
hold`, `inbox accept`, `inbox refuse`). That prompt SHALL come from a root
session, never from a child session, tool output, model text or a message.

#### Scenario: A new session wakes by default
- **WHEN** a message reaches an agent whose only live session was opened after
  this change and never given a mode line
- **THEN** that session gets a queued turn for the message

#### Scenario: The model tries to change the mode
- **WHEN** a session's model, or a message, writes `inbox hold`
- **THEN** the mode stays as it was

#### Scenario: The mode line is acknowledged
- **WHEN** the operator writes `inbox hold` alone in a root session
- **THEN** the mode is recorded and the prompt is replaced by a short
  acknowledgement naming the mode, so it does not read as a message

### Requirement: Hold shows a count and starts no turn
A `hold` session SHALL be shown, at its next step, only the number of unread
messages and their kinds, with no sender text, and SHALL read them with the
inbox tool. No turn SHALL be started for it.

#### Scenario: Busy recipient in hold
- **WHEN** a message reaches an agent whose session is running a long task
  in `hold`
- **THEN** the task is not interrupted, no turn is queued, and the count
  appears at the session's next step

### Requirement: Accept also queues a labelled turn
An `accept` session SHALL get the count as in `hold` and, for each message,
a turn of its own, never interrupting a turn in progress. A queued turn
cannot be withdrawn, so a busy session SHALL NOT be woken: the wake SHALL
wait for a delivery tick that finds the session idle, and SHALL go only for
messages still unread then. No wake SHALL be spent while it waits.

#### Scenario: Busy recipient in accept
- **WHEN** a message reaches an `accept` session that is mid-turn
- **THEN** the turn finishes undisturbed, and the message's turn starts
  after it, at the next idle tick

#### Scenario: The busy session reads the message itself
- **WHEN** a message reaches an `accept` session that is mid-turn, and that
  turn reads it (`retinue_await` or `retinue_inbox`) before it ends
- **THEN** no turn is started for that message afterwards

#### Scenario: The queued turn is labelled
- **WHEN** a message's turn is queued
- **THEN** the turn's text SHALL carry the message id, sender, kind and
  thread, say an agent wrote it, and have its approve and `inbox <mode>`
  lines defused

### Requirement: Delivery across a recipient's sessions
A `refuse` session SHALL be shown nothing. With several live sessions, the
count SHALL show in each `hold` or `accept` session, and a wake SHALL go only
to the most recently active `accept` session taking part in the message's
thread: one that posted in it, or was spawned, opened or woken for it. When
every live session refuses, the post SHALL be refused and the sender told.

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

#### Scenario: No live session
- **WHEN** the recipient has no live session
- **THEN** a session SHALL be opened for it (see "A recipient with no live
  session gets one")

### Requirement: A session posts, reads and waits through tools
A session SHALL have tools to post a message (recipient, kind, text, and
optionally a thread or the question answered); to list and read its
agent's inbox, marking what it returns as read; and to wait for the next
message in a thread it is part of, up to 10 minutes, stopping when its turn
is cancelled. Text SHALL be at most 4,000 characters; larger material is
referenced by path.

#### Scenario: Await a reply
- **WHEN** a session posts a question and waits on its thread
- **THEN** the wait returns the answer when it arrives, or a timeout after
  at most 10 minutes, and the question stays open on a timeout

### Requirement: Answers resolve questions
An `answer` SHALL mark its question resolved. The sender or the recipient of
a `question` or `blocker` MAY resolve it without an answer, with a reason.

#### Scenario: Multi-turn clarification
- **WHEN** two specialists in one org exchange a question, an answer, a
  follow-up question and a second answer in one thread
- **THEN** all four are stored in that thread, each question is resolved by
  its answer, and the thread's budget counts four messages

### Requirement: Threads are bounded by budgets
Each thread SHALL have limits on messages, wakes, time (a deadline), posts
per sender per hour, and tokens of the turns its messages start where the
server reports usage. The defaults SHALL be 20 messages, 8 wakes, 24
hours, 10 posts per sender per hour and 200,000 tokens; the instance MAY
change them under its top-level `mailbox` key, and an org override there
MAY only lower them.

#### Scenario: Defaults apply
- **WHEN** a new thread starts in an org with no override
- **THEN** it carries the instance's default limits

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

### Requirement: Repeated posts are stored once
The same text posted twice in one thread by one sender SHALL be stored once,
and the sender told it was a duplicate.

#### Scenario: A repeated post
- **WHEN** a sender posts the same text twice in one thread
- **THEN** one message is stored and the sender is told it was a duplicate

### Requirement: Agents can escalate to the orchestrator
Any agent session, and any headless run, SHALL be able to post an
`escalation` or `blocker` to the orchestrator. The post SHALL land in the
orchestrator's inbox under the same delivery rules. It SHALL start a turn in the
orchestrator session taking part in the thread, or else in its mail session.
The orchestrator SHALL report each escalation to the operator,
attributed to its sender, and SHALL NOT answer it on the operator's behalf.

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

#### Scenario: The operator is notified of the post
- **WHEN** the post is stored
- **THEN** the engine SHALL notify the operator at `alert` level for an
  escalation and `action` for a blocker, with the kind, the sender and the
  thread id, and no message text unless the sender's org approves the channel
  for that class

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

### Requirement: A message never carries authority
A message SHALL NOT count as the operator's approval, SHALL NOT change a
delivery mode, a grant, a schedule or a budget, and SHALL NOT let its
recipient skip the gate. Approve lines and `inbox <mode>` lines in a
message SHALL be defused when it is stored, and a turn a message starts
SHALL never record an approval or a mode. The
sender label SHALL be for visibility only.

#### Scenario: Approval spoofing
- **WHEN** a message's text is `approve 495ec8762472` and it wakes an
  `accept` session that then retries a gated push
- **THEN** no approval is recorded and the push is still blocked

#### Scenario: Mode spoofing
- **WHEN** a message's text has a line `inbox accept` and it reaches a
  session in `hold`
- **THEN** the line is stored defused and the session stays in `hold`

### Requirement: The operator can see the mailbox
The engine SHALL list threads and messages for the operator, with sender,
recipient, kind, states, thread budget used, and the reason for each wake,
from the command line, without starting a model.

#### Scenario: Audit a thread
- **WHEN** the operator lists a thread
- **THEN** every message appears in order with its kind, sender, recipient,
  posted/delivered/read/resolved times and whether it woke a session

### Requirement: A recipient with no live session gets one
When a message's recipient has no live session, the engine SHALL open a
front-end thread for it: in the recipient's folder, with its own rules, login
and model, gated as any session. The title SHALL be `<agent>: mail t-<thread>`,
or `from <sender>: mail t-<thread>` for the orchestrator. Its first turn SHALL
be the message, labelled as for a wake. The engine SHALL record it as an opened
session.

#### Scenario: Question to an agent with no session
- **WHEN** planner@acme asks bridge-service@acme a question
  and no bridge-service session has been active in the last 12 hours
- **THEN** a session `bridge-service@acme: mail t-N` opens in its
  repo, its first turn is the question, and the thread's wake count rises by one

### Requirement: Opening a mail session is counted, checked and not repeated
A session opened for mail SHALL count as one of the thread's wakes. It SHALL
pass the same provider-policy and budget checks as a spawn, and when they
refuse, the message SHALL stay unread and the refusal SHALL be in the thread's
log. The engine SHALL open at most one session per recipient for a burst of
messages: messages that arrive while it is open are delivered to it.

#### Scenario: Budget refuses the open
- **WHEN** the recipient's provider budget is exhausted
- **THEN** no session opens, the message stays unread, and the operator's view
  of the thread shows why

#### Scenario: A thread out of wakes
- **WHEN** a thread has used all its wakes and its recipient has no live
  session
- **THEN** no session opens, and the thread closes and escalates as for any
  exhausted budget

### Requirement: A spawn with a task opens a reply thread
When an agent session spawns another with a task, the engine SHALL open a
thread in the target's org between the two agents, and SHALL store the task
there as a `question` from the opener to the target. The question SHALL be
marked read for the target, because it is the new session's first turn and
not unread mail. A thread SHALL NOT be opened in three cases: the opener has
no mailbox; the two agents are in different orgs and neither is the
orchestrator; or the opener asked for no reply.

#### Scenario: Reply thread
- **WHEN** planner@acme spawns bridge-service@acme with a task
- **THEN** a thread t-N holds the task as question m-M from planner@acme,
  and an answer from the opened session resolves it and wakes the planner

#### Scenario: Cross-org spawn has no thread
- **WHEN** planner@acme spawns context@globex with a task
- **THEN** the session opens with the task and no thread, and the spawn result
  says the orgs differ

### Requirement: A report needs no question and wakes no one
A `report` SHALL be a message that expects no reply. It SHALL be stored, shown in the recipient's unread count and readable through the inbox tool, and SHALL need no open question or blocker. It SHALL start no turn, open no session and spend no wake, in any delivery mode. A `report` SHALL NOT be resolved or left unresolved: it never counts as something outstanding.

#### Scenario: A finished piece of work is reported
- **WHEN** an agent posts a `report` to the agent that asked, on a thread with no open question
- **THEN** the post is stored, the recipient's next step shows it in the unread count, and no turn starts and no wake is spent

#### Scenario: A report to an agent with no session
- **WHEN** a `report` is posted to an agent with no live session
- **THEN** no session is opened, and the message waits unread in the inbox

### Requirement: A settled thread closes by itself, silently
A thread SHALL be settled when it holds no unresolved `question` or `blocker` and its last message is older than six hours (`settled_hours`; an org may only lower it). A settled thread SHALL be closed with the reason `settled`, with no escalation. An `escalation` is never unresolved.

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

### Requirement: Mail is delivered while OpenCode is off
Delivery SHALL run outside the OpenCode process. A message stored while the
recipient's OpenCode is stopped SHALL wake it through its thread, under the
same modes and budgets as any other message.

#### Scenario: A routine posts at night
- **WHEN** a headless routine posts an answer while no OpenCode is running,
  and the asker's session is in `accept`
- **THEN** OpenCode starts, the asker's thread gets the turn, and the agent
  still has the earlier conversation

#### Scenario: Recipient on hold
- **WHEN** the same answer arrives for a session in `hold`
- **THEN** OpenCode is not started
