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
