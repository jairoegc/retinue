## REMOVED Requirements

### Requirement: Only the orchestrator runs fixes, and asks unless safe
**Reason**: The orchestrator is retired.
**Migration**: The doctor proposes each fix and the operator approves it.

## ADDED Requirements

### Requirement: The doctor proposes fixes and the operator approves them
The doctor SHALL name one exact command per fix. In an interactive doctor
session, running it SHALL raise a card for the operator. A scheduled or
delegated doctor run SHALL run no fix. Re-authorising a login SHALL always be
steps for the operator.

#### Scenario: A stopped unit
- **WHEN** the report's only red item is a stopped unit, in a doctor session
- **THEN** the doctor proposes the restart, and it runs only after the card is granted

#### Scenario: Scheduled check
- **WHEN** a scheduled doctor run finds the same problem
- **THEN** it reports the command and changes nothing
