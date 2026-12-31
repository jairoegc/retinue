## ADDED Requirements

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

## MODIFIED Requirements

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
