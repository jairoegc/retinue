## ADDED Requirements

### Requirement: A routine may end when its condition is met
A routine MAY carry a stop condition. When a run reports it met, the routine
SHALL notify the operator and remove itself.

#### Scenario: Ticket reaches QA
- **WHEN** a routine that watches a ticket until QA finds it in QA
- **THEN** the operator is notified and the routine and its timer are gone
