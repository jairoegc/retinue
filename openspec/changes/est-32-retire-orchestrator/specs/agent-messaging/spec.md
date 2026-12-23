## REMOVED Requirements

### Requirement: Messages are addressed to an agent in the sender's org
**Reason**: Its exception for the orchestrator goes with the orchestrator.
**Migration**: See "Messages stay in the sender's org, with the operator as the only exception".

### Requirement: Agents can escalate to the orchestrator
**Reason**: The orchestrator is retired.
**Migration**: See "Blockers and escalations reach the operator".

## ADDED Requirements

### Requirement: Messages stay in the sender's org, with the operator as the only exception
A message SHALL be addressed to an agent, named in any form `agent-addressing`
accepts: a roster agent, or the implicit agent of a repo under an org folder.
The recipient SHALL be in the same org as the sender, except that a `blocker`
or an `escalation` MAY be addressed to the operator. A post to an unknown
agent, to an agent of another org, or to the sender itself SHALL be refused
with the reason. There SHALL be no broadcast.

#### Scenario: Cross-org post
- **WHEN** an Acme agent posts to a Globex agent
- **THEN** nothing is stored and the reason names the org rule

#### Scenario: Escalation from any org
- **WHEN** a Globex agent posts an escalation to the operator
- **THEN** it is stored and the operator is notified

#### Scenario: Mail to an unrecruited repo
- **WHEN** planner@acme posts a question to `shared-utils`, a repo under
  the Acme folder that the roster does not list
- **THEN** it is stored for `shared-utils@acme`

### Requirement: Blockers and escalations reach the operator
A `blocker` or an `escalation` to the operator, including the one the engine
posts when a thread runs out of budget, SHALL notify the operator with the
kind, the sender and a link to the sender's front-end thread, and no message
text unless the org approves the channel for it. It SHALL start no agent turn.
The operator SHALL answer in the sender's own thread, and that SHALL resolve
it.

#### Scenario: A worker is blocked
- **WHEN** a developer agent posts a blocker to the operator
- **THEN** the notice opens that agent's thread, and the operator's reply there
  resolves the blocker

#### Scenario: A headless run is blocked
- **WHEN** a routine with no thread posts a blocker
- **THEN** the notice opens the agent's mail thread, which holds the blocker
