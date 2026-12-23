## REMOVED Requirements

### Requirement: The orchestrator runs from the instance with engine instructions
**Reason**: No agent runs from the instance any more.
**Migration**: The instance folder holds configuration, docs and the roster only.

## ADDED Requirements

### Requirement: The instance is configuration, not an agent
The instance folder SHALL hold the operator's configuration, roster and docs,
and SHALL NOT be the home of a roster agent. Services and timers SHALL run
engine code without starting a session there.

#### Scenario: Roster names the instance as a home
- **WHEN** a roster agent's home is the instance folder
- **THEN** the doctor reports it red
