## REMOVED Requirements

### Requirement: Messages stay in the sender's org, with the operator as the only exception
**Reason**: A question and its answer may now cross orgs on the operator's card.
**Migration**: See "Messages stay in the sender's org, except on the operator's card".

## ADDED Requirements

### Requirement: Messages stay in the sender's org, except on the operator's card
A message SHALL be addressed to an agent in the sender's org, in any form
`agent-addressing` accepts. Two exceptions apply: a `blocker` or an
`escalation` MAY go to the operator, and a `question` and its `answer` MAY
cross orgs on the operator's card. Any other cross-org post, a post to an
unknown agent and a post to the sender itself SHALL be refused with the
reason. There SHALL be no broadcast.

#### Scenario: Cross-org report
- **WHEN** an Acme agent posts a `report` to a Globex agent
- **THEN** nothing is stored, no card appears and the reason names the org rule

#### Scenario: Escalation from any org
- **WHEN** a Globex agent posts an escalation to the operator
- **THEN** it is stored and the operator is notified

#### Scenario: Mail to an unrecruited repo
- **WHEN** planner@acme posts a question to `shared-utils`, a repo under
  the Acme folder that the roster does not list
- **THEN** it is stored for `shared-utils@acme`

### Requirement: A cross-org message is delivered only after the operator reads it
A question to an agent of another org, and its answer, SHALL each raise a card
with both agents, both orgs and the full text, and SHALL be delivered only when
the operator grants that card. A grant SHALL cover one message. A headless run
SHALL NOT send one.

#### Scenario: Question and answer
- **WHEN** the operator grants an Acme agent's question to a Globex agent, and
  that agent answers
- **THEN** the answer waits on its own card before the Acme agent sees it

#### Scenario: Declined
- **WHEN** the operator declines the card
- **THEN** the recipient sees nothing and the sender is told it was declined

### Requirement: A cross-org message carries only text
A cross-org message SHALL be refused, before any card, when it holds a local
path or anything the secrets guard refuses. It SHALL give the recipient no
access to the sender's files, memory or session.

#### Scenario: A path in the question
- **WHEN** the question names a file in the sender's repo
- **THEN** it is refused and the sender is told to put the needed text in the message
