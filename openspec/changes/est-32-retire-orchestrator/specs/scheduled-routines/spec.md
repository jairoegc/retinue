## REMOVED Requirements

### Requirement: A routine is added only on the operator's request
**Reason**: It made the orchestrator the only one that adds routines.
**Migration**: See "A routine is added on the operator's card".

## ADDED Requirements

### Requirement: A routine is added on the operator's card
A session SHALL add or remove a routine only for an agent of its own org, and
only after the operator grants a card that shows the agent, the calendar, the
expiry and the full task. The session SHALL then tell the operator the id and
the next run.

#### Scenario: Weekly report
- **WHEN** the operator asks the admin for a report every Monday at 08:40
- **THEN** a card shows the calendar and the task, and granting it adds the routine

#### Scenario: Routine for another org's agent
- **WHEN** a session asks for a routine on an agent of another org
- **THEN** it is refused before any card
