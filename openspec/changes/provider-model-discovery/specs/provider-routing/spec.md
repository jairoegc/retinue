## ADDED Requirements

### Requirement: An unoffered model is not reported as a login problem
When a run fails because its account does not offer the requested model, the
failure SHALL name the account and the model and SHALL NOT suggest logging in.
A login hint SHALL appear only for an authentication error.

#### Scenario: Unknown model id
- **WHEN** a delegation to `github-copilot/auto` fails with "Model unavailable" on a logged-in account
- **THEN** the message says the account does not offer that model, and no login command is printed

#### Scenario: Missing login
- **WHEN** a delegation fails with an authentication error
- **THEN** the message names the account and the login command
