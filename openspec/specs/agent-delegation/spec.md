# agent-delegation Specification

## Purpose
How the orchestrator runs other agents in their own repos, carries their results back with attribution, and keeps session continuity.

## Requirements

### Requirement: The orchestrator delegates and synthesises with attribution
The orchestrator SHALL turn a request into delegations to roster agents and return
one answer that states which agent produced each part.

#### Scenario: Request spanning two agents
- **WHEN** the operator asks "status of journey J2 and what the AI usage
  policy says about its data"
- **THEN** the orchestrator delegates status to `planner@acme` and policy to
  `context@acme`, and answers once, attributing each part

### Requirement: A delegated agent runs inside its own repo
The orchestrator SHALL run a delegated agent as a separate OpenCode process whose
working directory is that agent's home repo, so that the agent loads its
own `AGENTS.md` chain, the gate plugin and its skills.

#### Scenario: planner@acme gets Acme rules
- **WHEN** the orchestrator delegates to `planner@acme`
- **THEN** the run loads the `acme` org's rules and the planner repo's, and not
  the orchestrator's own

#### Scenario: Gate plugin in every run
- **WHEN** the orchestrator delegates to any agent
- **THEN** the gate canary proves the plugin live before the model is called

### Requirement: Delegations start fresh; resuming is opt-in
Each delegation SHALL start a new session in the agent's repo by default.
The orchestrator SHALL store the session id returned by each delegated run, and
SHALL resume it only when a follow-up depends on material from that run
that is not in the agent's answer.

#### Scenario: Ordinary follow-up
- **WHEN** the operator asks a follow-up that planner@acme's earlier answer
  already covers
- **THEN** the orchestrator starts a fresh planner@acme session and puts the relevant
  part of that answer in the prompt

#### Scenario: Follow-up that needs the agent's working material
- **WHEN** a follow-up needs what planner@acme fetched but did not report
- **THEN** the orchestrator resumes planner@acme's stored session, which remembers the
  earlier run

### Requirement: Delegated runs never block on prompts or write externally
A delegated run SHALL deny permission prompts instead of waiting, SHALL be
limited to the tools the roster allows for that agent, and SHALL return any
external write as a draft to the orchestrator.

#### Scenario: planner@acme wants to edit a Jira issue
- **WHEN** a delegated planner@acme run concludes an issue needs editing
- **THEN** it returns the proposed edit as a draft; the orchestrator passes it to
  the gate and the operator

### Requirement: Durable state lives in files with one owner
State that must outlive a conversation SHALL be written to files under the
engine's state folder (`~/.local/state/retinue/`), each file with exactly
one writer agent declared in the roster. Configuration the operator edits
SHALL stay in the instance, owned by the operator.

#### Scenario: Non-owner write
- **WHEN** an agent other than the owner tries to write a state file
- **THEN** the write is blocked

#### Scenario: Owner writes in the state folder
- **WHEN** the orchestrator records a delegation session id
- **THEN** it lands in the state folder's `sessions.json`, and the
  instance repo's `git status` shows nothing new

### Requirement: A delegation chooses a model by the work's tier
A delegation SHALL take a tier — `smart`, `standard` or `fast` — resolve a model
from it inside the org's provider order, and report the provider, tier and model
it chose before the work starts. An explicit model SHALL win over the tier and
SHALL be refused if its provider is not in the org's list.

#### Scenario: Delicate work
- **WHEN** a delegation is marked `smart`
- **THEN** it runs on the first provider in the org's order that offers a smart
  model, and the report names it

#### Scenario: Repetitive work
- **WHEN** a delegation is marked `fast`
- **THEN** it runs on the fast model of that same order, typically the cheapest
  of the first provider

#### Scenario: Explicit model
- **WHEN** the operator names a model
- **THEN** that model runs, provided its provider is in the org's list

#### Scenario: Nothing resolves
- **WHEN** no model in the org's order serves the tier
- **THEN** the delegation is refused with the list it tried, and nothing runs
