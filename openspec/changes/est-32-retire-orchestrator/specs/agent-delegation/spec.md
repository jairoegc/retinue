## REMOVED Requirements

### Requirement: The orchestrator delegates and synthesises with attribution
**Reason**: The orchestrator is retired.
**Migration**: The operator picks the agent; an agent may delegate inside its org.

### Requirement: Delegated runs never block on prompts or write externally
**Reason**: It returned drafts to the orchestrator and the gate agent.
**Migration**: See "A delegated run answers its caller".

## ADDED Requirements

### Requirement: An agent delegates inside its own org
A roster agent's session SHALL be able to delegate to another roster agent of
the same org through a tool, and SHALL say in its answer which agent produced
each part. A delegation to another org, or from a delegated run, SHALL be
refused with the reason.

#### Scenario: Planner asks context
- **WHEN** `planner@acme` delegates a question to `context@acme`
- **THEN** the run starts in the context agent's repo and its answer returns to
  the planner's session

#### Scenario: Another org
- **WHEN** `planner@acme` delegates to an agent of Globex
- **THEN** it is refused and names the org rule

#### Scenario: Chain
- **WHEN** a delegated run tries to delegate
- **THEN** it is refused

### Requirement: A delegated run answers its caller
A delegated run SHALL deny permission prompts instead of waiting, SHALL use
only the tools the roster allows for that agent, and SHALL return the exact
text of any external write to the session that delegated, which makes the call
under its own card.

#### Scenario: A ticket needs an edit
- **WHEN** a delegated run concludes that a ticket needs an edit
- **THEN** it returns the text and writes nothing
