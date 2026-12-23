## REMOVED Requirements

### Requirement: An OpenCode agent can be opened as a session on a server
**Reason**: Sessions open only as front-end threads.
**Migration**: `spawn open` starts a thread and reports its title and session id.

## ADDED Requirements

### Requirement: The engine knows sessions from their own records
Each interactive session SHALL be recorded when it starts, with its id, title,
folder, agent and front-end thread, and its record SHALL say whether it is
busy. The engine SHALL list, wake and close sessions from these records,
without calling an OpenCode server.

#### Scenario: OpenCode is off
- **WHEN** the engine lists live sessions while the front-end has stopped OpenCode
- **THEN** the sessions are listed as idle

#### Scenario: A thread opened by hand
- **WHEN** the operator opens a thread in an agent's repo
- **THEN** its session is recorded with that agent
