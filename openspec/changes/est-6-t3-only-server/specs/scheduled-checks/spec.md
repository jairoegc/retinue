## MODIFIED Requirements

### Requirement: The brief reaches the phone as a session the operator can answer
The brief SHALL be delivered as a front-end thread named
`orchestrator: brief <weekday> <day>`, whose final turn holds the brief and
ends by sending one push line of at most 150 characters, leading with
what to act on. The session SHALL stay open for the operator's reply, and
SHALL be closed by the existing idle sweep, not by the run.

#### Scenario: Operator replies to the brief
- **WHEN** the operator opens the brief session on the phone at 08:00
- **THEN** the session is still open and answers follow-ups with
  the orchestrator's usual delegation

#### Scenario: Next day's sweep
- **WHEN** a session is opened more than 12 h after the brief went idle
- **THEN** the brief session is closed
