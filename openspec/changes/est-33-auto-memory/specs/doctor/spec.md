## REMOVED Requirements

### Requirement: The passive check covers learning
**Reason**: `learn`, `LEARNED.md` and its branches are removed.
**Migration**: See "The passive check covers memory".

## ADDED Requirements

### Requirement: The passive check covers memory
The `memory` area SHALL be red when a store cannot be written or its cloud
features are on. It SHALL be amber when capture has not run for two days or
the local model has not answered for a week. It SHALL show how many notes are
candidates, confirmed and archived per agent.

#### Scenario: Capture stopped
- **WHEN** the capture timer last ran three days ago
- **THEN** the area is amber and names the unit
