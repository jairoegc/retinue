## REMOVED Requirements

### Requirement: The passive check covers the OpenCode server
**Reason**: The server unit, its health task and its password are gone.
**Migration**: The `opencode` area checks what T3 starts.

## ADDED Requirements

### Requirement: The passive check covers the OpenCode that T3 starts
The `opencode` area SHALL be red when the front-end service is down, when the
provider does not use retinue's wrapper, or when the wrapper would refuse to
start. It SHALL be amber when an old server unit is still installed or when
mail delivery has not run in the last ten minutes. A stopped OpenCode SHALL
NOT be a fault. The check SHALL NOT read any login or password.

#### Scenario: OpenCode stopped by T3
- **WHEN** no session has run for an hour and no OpenCode process exists
- **THEN** the area is green

#### Scenario: Provider points at the plain binary
- **WHEN** the provider's binary is `opencode` and not the wrapper
- **THEN** the area is red, since threads would run without the gate

#### Scenario: Delivery stopped
- **WHEN** the delivery timer has not run for ten minutes
- **THEN** the area is amber and names the unit
