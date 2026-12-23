## ADDED Requirements

### Requirement: The operator sees every org in one read-only view
The engine SHALL print, from a terminal and without a model, for each org: its
live sessions, open blockers and questions, dev tasks, routines with their
next run, and open work items with their stage. It SHALL change nothing. It
SHALL be refused to agent sessions, which see only their own org's part.

#### Scenario: What is waiting
- **WHEN** the operator runs the status command
- **THEN** each org's open blockers come first, with the agent and the thread

#### Scenario: An agent runs it
- **WHEN** an Acme session asks for the status
- **THEN** it gets only Acme's lines
