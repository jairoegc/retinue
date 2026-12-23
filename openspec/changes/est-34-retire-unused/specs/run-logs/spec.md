## ADDED Requirements

### Requirement: The operator gets one spend summary a month
On the first day of each month the engine SHALL send the operator one notice
with the previous month's spend per org and per provider. It SHALL say which
amounts are billed and which are only a list price on a flat plan. No model
SHALL be called for it.

#### Scenario: A flat plan
- **WHEN** a month's rows for a provider come from a flat subscription
- **THEN** the summary marks that amount as list price, not as money spent
