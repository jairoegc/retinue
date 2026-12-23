## ADDED Requirements

### Requirement: A sandboxed run cannot read its provider credential
For every provider the credential broker serves, a sandboxed run SHALL reach
the model without its account's long-lived credential being readable inside
the sandbox. The run SHALL hold at most a token bound to that run, which
SHALL stop working when the run ends.

#### Scenario: Reading the login store
- **WHEN** a sandboxed run on a brokered provider reads its account's login store
- **THEN** it finds no provider key

#### Scenario: Token after the run
- **WHEN** a run token is used after its run has exited
- **THEN** the broker refuses it

### Requirement: The broker forwards only to the run's provider
The broker SHALL forward a run's requests only to the API host of the
provider the run was started for.

#### Scenario: Request to another host
- **WHEN** a sandboxed run sends a request through the broker naming a different host
- **THEN** the broker refuses it and forwards nothing

### Requirement: A brokered run without a broker does not start
When a run's provider is brokered and the broker is unreachable, the run SHALL
return not ok with subtype `broker-unavailable`, and the credential store
SHALL NOT be mounted as a fallback.

#### Scenario: Broker down
- **WHEN** the broker service is stopped and a delegation to a brokered provider starts
- **THEN** the run fails with `broker-unavailable` and the model is not called

### Requirement: The doctor names providers whose key runs can read
The passive check SHALL list each provider that sandboxed runs reach without
the broker.

#### Scenario: Unbrokered provider
- **WHEN** a provider in the roster is not served by the broker
- **THEN** the doctor reports it as "key readable by runs" in amber
