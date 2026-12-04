# claude-accounts Specification

## Purpose

Which Claude login an agent's session runs on, chosen by the agent's org.

## Requirements

### Requirement: An org may name the Claude config directory its sessions use
The instance SHALL allow each org to carry a `claude_config_dir`. A session
for an agent whose org names one SHALL run with `CLAUDE_CONFIG_DIR` set to
it. A session for an org naming none SHALL run on the default `~/.claude`.

#### Scenario: Corporate org
- **WHEN** the orchestrator delegates to `planner@acme` and `acme` names `~/.claude-corp`
- **THEN** the run's `CLAUDE_CONFIG_DIR` is `~/.claude-corp`

#### Scenario: Personal org
- **WHEN** the orchestrator delegates to an agent of `agents`, which names none
- **THEN** the run uses the default `~/.claude`

### Requirement: Every way of starting a session applies the org's directory
Every OpenCode run that reaches Claude SHALL use the login of its working folder's
org, chosen by the engine's login wrapper. This covers delegations, server
sessions, dev tasks, and scheduled check runs and their reports. The wrapper
SHALL set `CLAUDE_CONFIG_DIR` itself and SHALL NOT take it from the
environment of the shell or unit that started the run.

#### Scenario: Delegation to a corporate agent
- **WHEN** the orchestrator delegates to `planner@acme` and `acme` names `~/.claude-corp`
- **THEN** Claude runs with `CLAUDE_CONFIG_DIR` set to `~/.claude-corp`

#### Scenario: Resume
- **WHEN** the operator resumes a delegated session of a repo whose org names `~/.claude-corp`
- **THEN** the session continues in the same provider account, and Claude runs under `~/.claude-corp`

#### Scenario: Check run from a shell on the other login
- **WHEN** a scheduled check runs headless and the process that started it has `CLAUDE_CONFIG_DIR` set to a different login than the orchestrator's org
- **THEN** the check run's Claude login is the orchestrator's org directory

#### Scenario: Check run with nothing set
- **WHEN** a scheduled check runs headless from a unit that sets no `CLAUDE_CONFIG_DIR`
- **THEN** the check run's Claude login is still the orchestrator's org directory

### Requirement: Usage reporting follows each org's directory
`usage_report.py` SHALL report each agent's runs from the spend ledger and the
delegation log. It SHALL report the subscription limits once for every
configured directory, each labelled with the directory it belongs to. A
login that cannot report SHALL show that under its own label and SHALL NOT
hide the others.

#### Scenario: Agent on the corporate login
- **WHEN** the usage report runs and `planner@acme` ran on the subscription
- **THEN** its rows come from the ledger entries of `planner@acme`

#### Scenario: Two logins
- **WHEN** the usage report prints the subscription limits and two directories are configured
- **THEN** it shows one block per directory, each from `/usage` run with that directory as `CLAUDE_CONFIG_DIR`

#### Scenario: One login signed out
- **WHEN** `/usage` yields nothing for one of the two directories
- **THEN** that directory's block says the limits are unavailable and the other block is unchanged
