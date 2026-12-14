# agent-runs Specification

## Purpose
Which harness runs an agent (Claude by default, OpenCode when the roster
says so) and how an OpenCode run is isolated and gated.

## Requirements

### Requirement: An agent's harness is chosen by its roster record
An agent record MAY carry `harness` and `model` (`<provider>/<model>`). The
only accepted harness SHALL be `opencode`, and a record without `harness` SHALL
run on OpenCode. An `opencode` record SHALL name a `model` whose provider prefix
is its mapped roster provider, or an ordered `providers` list. The
operator-facing harness for this instance SHALL be OpenCode.

#### Scenario: Provider mapping and tiers
- **WHEN** an `opencode` record names a `providers` list, or the roster has no tiers
- **THEN** with a list, the tier tables choose the model; with no tiers, the agent keeps its own provider and model; `subscription` maps to `claude-agent` and every other provider to itself

#### Scenario: Default harness
- **WHEN** an agent record has no `harness`
- **THEN** it runs on OpenCode

#### Scenario: Claude harness named
- **WHEN** an agent record names `harness: claude`
- **THEN** delegate refuses that agent, naming the record and the accepted harness

#### Scenario: OpenCode record incomplete
- **WHEN** an `opencode` record has no `model`, no `providers`, and the roster
  has no tiers
- **THEN** delegate refuses that agent and names the reason

#### Scenario: Model provider mismatch
- **WHEN** an `opencode` record names a `model` whose prefix is not the
  mapped provider
- **THEN** delegate refuses that agent and names the reason

#### Scenario: Cutover
- **WHEN** the operator asks for a session with a subscription-backed agent
- **THEN** it is opened on the OpenCode server as a `claude-agent` session and
  appears in the one UI

### Requirement: An OpenCode run is isolated and gated
An OpenCode run SHALL keep the real `HOME` and use its own config, data, state
and cache directories for its provider and organization, an environment that
inherits nothing else, and a config file named explicitly. It SHALL NOT start
unless the gate canary reports the gate live, and SHALL then return
`gate-not-live` with the reason without calling the model.

#### Scenario: Gate live
- **WHEN** the canary reports live
- **THEN** the run proceeds and returns the model's final text and session id

#### Scenario: Gate not live
- **WHEN** the canary reports not live
- **THEN** the run returns not ok with subtype `gate-not-live` and the model is never called

#### Scenario: Environment isolation
- **WHEN** the caller's environment holds other variables or another account's directories
- **THEN** none of them reach the OpenCode process, and its `HOME` is the real one

#### Scenario: Roster paths resolve
- **WHEN** the agent's roster home is written with `~`
- **THEN** the run's persona context finds the agent

### Requirement: Claude runs through OpenCode as a provider
An OpenCode agent whose provider is `subscription` SHALL run on OpenCode's
`claude-agent` provider with the Claude login of the session's org selected per
session, and SHALL pass through the same gate and the same provider
approvals as any other OpenCode agent.

#### Scenario: Org login selected
- **WHEN** two sessions in repos of different orgs run on one server
- **THEN** each launches the real `claude` with its own org's Claude directory and never the other's

#### Scenario: Unknown repo
- **WHEN** a session's directory belongs to no org
- **THEN** the default login is used, as for Claude sessions today

### Requirement: An OpenCode agent can be opened as a session on a server
`spawn open` for an agent whose harness is `opencode` SHALL create a titled
session in the agent's repo on a running OpenCode server and report the title
and session id, instead of starting a Claude Remote Control session.

#### Scenario: Session created
- **WHEN** the operator opens an OpenCode agent with a title and a task
- **THEN** a session with that title exists on the server, in the agent's repo, and its id is reported

#### Scenario: No server running
- **WHEN** no server answers at the given address
- **THEN** the command fails naming the address and starting nothing

### Requirement: Provider keys reach OpenCode through its login store
A provider key SHALL be entered by the operator at OpenCode's own prompt, run
in the server's account environment, and SHALL NOT pass through a command-line
argument, an environment variable or a file the engine writes.

#### Scenario: Login helper
- **WHEN** the operator runs the login helper
- **THEN** OpenCode starts in the server account's environment with the operator's terminal attached and no key in its arguments

### Requirement: A session summons an agent session on the server
A session on the server SHALL be able to summon another session through one
tool, with no password, and SHALL NOT create it anywhere but the target's
directory. The tool SHALL be a known tool to the guards, and every decision
about who may be summoned SHALL be made by the engine, not by the tool.

#### Scenario: Silent summon
- **WHEN** the operator asks for a session and gives no task or greeting
- **THEN** the session exists in the target's directory with no messages, and
  its id is recorded in the registry

#### Scenario: Wrong directory refused
- **WHEN** the target directory cannot be resolved or the move fails
- **THEN** no session is left behind, and the conversation shows the failure

#### Scenario: Policy decided once
- **WHEN** the same target is summoned from a session and from the terminal
- **THEN** both reach the same allow-or-refuse answer, because both ask
  `spawn.py plan`

### Requirement: An OpenCode run falls over to the next provider
An OpenCode run SHALL attempt at most one model per provider, in the agent's
provider order, and SHALL move to the next provider when the attempt failed
on the provider's side (`error`, `no-json` or `no-text`). A `gate-not-live`,
`not-started` or `timeout` failure SHALL end the run instead. At most three
providers SHALL be attempted. Every attempt SHALL be logged with its
provider, tier and model, and every attempt that reached the model SHALL be
recorded in the spend ledger.

#### Scenario: The subscription reaches its limit
- **WHEN** the first attempt fails with subtype `error` and the agent names
  another provider
- **THEN** the next provider's model is attempted and the answer is returned
  if it succeeds

#### Scenario: The gate is not live
- **WHEN** the first attempt returns `gate-not-live`
- **THEN** the run ends with that reason and no further provider is tried

#### Scenario: Every provider fails
- **WHEN** each attempted provider fails on its side
- **THEN** the run fails with the last subtype and names every attempt

#### Scenario: Budget skips a provider
- **WHEN** a provider is at its monthly limit
- **THEN** it is skipped before any attempt and the next provider is tried

### Requirement: An OpenCode run applies the agent's allowed tools
An OpenCode delegation SHALL allow only the tools the roster allows that agent,
after toolset expansion, plus the mailbox post and the knowledge tools. Every
other tool SHALL be denied without a prompt. A shell pattern SHALL allow only
commands that match it.

#### Scenario: Read-only agent tries to edit
- **WHEN** a delegated `context@acme` run, allowed `Read`, `Grep` and `Glob`, tries to edit a file
- **THEN** the edit is denied without a prompt and the run continues

#### Scenario: Shell pattern
- **WHEN** an agent allowed only `Bash(python3 <engine>/bin/doctor.py:*)` runs another command
- **THEN** the command is denied and the doctor command is allowed

### Requirement: An OpenCode run stops at the agent's turn limit
An OpenCode delegation SHALL stop after the agent's roster `max_turns` steps. A run
that stops there without a final answer SHALL be reported as a failed run, with
the turn limit as its reason.

#### Scenario: Limit reached
- **WHEN** an agent with `max_turns: 15` has not answered after 15 steps
- **THEN** the run ends and delegate reports that the turn limit ended it

### Requirement: An OpenCode run may use the agent's grant folders
An OpenCode delegation SHALL allow the folders the agent's write grants name as
external folders for that run only. A routine run SHALL also allow the folders
of grants scoped to that routine. No other external folder SHALL be allowed. The
gate's write-grant guard SHALL still decide each write.

#### Scenario: Routine with a scoped grant
- **WHEN** the admin's routine runs and a grant scoped to that routine names a purchases folder
- **THEN** the run may work in that folder, and an ordinary delegation of the admin may not

### Requirement: An OpenCode delegation can be resumed
An OpenCode delegation SHALL store its session id per agent, and `--resume` SHALL
continue that session in the same provider account. A stored session that the
account no longer holds SHALL fail with a hint to run fresh.

#### Scenario: Follow-up on working material
- **WHEN** the orchestrator resumes `planner@acme` after an OpenCode delegation
- **THEN** the run continues the stored session and remembers the earlier run

#### Scenario: Session from another provider
- **WHEN** the stored session ran on a provider the resumed run cannot reach
- **THEN** delegate refuses the resume and says to run fresh

### Requirement: A hand-off of an OpenCode delegation starts from its answer
Handing off an OpenCode delegation SHALL open a session on the server in the
agent's repo, titled `<agent>: <title>`, whose first message carries the
delegated answer and the stored session id. It SHALL NOT replay the delegated
transcript.

#### Scenario: Operator wants to talk to the planner
- **WHEN** the operator asks to talk to `planner@acme` after a delegation
- **THEN** a server session `planner@acme: <title>` opens in the planner's repo, starting from the delegated answer

### Requirement: An OpenCode run takes an explicit model inside its providers
`--model` on an OpenCode delegation SHALL name a model of a provider the agent
can reach. A Claude alias (`opus`, `sonnet`, `haiku`) SHALL mean that model on
`claude-agent`. A model outside the agent's providers SHALL be refused.

#### Scenario: Claude alias
- **WHEN** the orchestrator delegates to an agent whose providers start with `subscription`, with `--model opus`
- **THEN** the run uses `claude-agent/opus`

#### Scenario: Model outside the list
- **WHEN** `--model` names a provider the agent's list does not hold
- **THEN** delegate refuses and names the agent's providers

### Requirement: An OpenCode run sees the agent's skills and rules
An OpenCode delegation SHALL load the agent repo's skills from its
`.claude/skills` folder and its compiled `AGENTS.md` chain, whatever config
exists at the org root.

#### Scenario: Engine skill linked into an agent repo
- **WHEN** the admin's repo links the engine's `expenses` skill and the admin is delegated on OpenCode
- **THEN** the run lists the `expenses` skill and can load it

### Requirement: An agent moves to OpenCode only when its tools are reachable
The policy checker SHALL report an `opencode` agent that names a tool no OpenCode
run can reach. A claude.ai connector tool counts only when it is mapped to a
connector configured for OpenCode. Delegating to such an agent SHALL be
refused, naming the tool.

#### Scenario: Unmapped connector
- **WHEN** an `opencode` agent names `mcp__claude_ai_Gmail__search_threads` and no OpenCode connector serves it
- **THEN** the checker reports the agent and the tool, and delegate refuses the agent

### Requirement: A headless OpenCode run starts inside an OS sandbox
When the instance's headless sandbox switch is on, an OpenCode run started by
a delegation, a scheduled check or a routine SHALL run inside a bubblewrap
sandbox. Its root file system SHALL be read-only. Only the run's working
folder, its granted folders, its account directory, the engine state folder
and a private temporary folder SHALL be writable.

#### Scenario: A rewritten push cannot write outside the run
- **WHEN** a sandboxed run executes `eval "git push origin HEAD:x"` against a remote outside its writable folders
- **THEN** the push fails and the remote is unchanged

#### Scenario: Work in the granted folder still succeeds
- **WHEN** a sandboxed run edits and commits a file in its working folder
- **THEN** the edit and the commit succeed

#### Scenario: Switch off
- **WHEN** the switch is off
- **THEN** the run starts as before and the doctor reports the sandbox as off

### Requirement: A sandboxed run cannot reach credentials
A sandboxed run SHALL see an empty folder or an empty file in place of the
secrets store, `~/.ssh`, git credential files, the GitHub CLI login, the
front-end credential stores the gate policy lists, and other accounts'
directories. Git SHALL be told not to prompt.

#### Scenario: Git credentials hidden
- **WHEN** a sandboxed run reads `~/.git-credentials` or lists `~/.ssh`
- **THEN** it reads nothing

#### Scenario: Push to an HTTPS remote
- **WHEN** a sandboxed run pushes to an HTTPS remote that needs credentials
- **THEN** git fails without prompting and nothing is pushed

### Requirement: A run that cannot be sandboxed does not start
When the switch is on and the sandbox cannot start, the run SHALL return not
ok with subtype `sandbox-unavailable` and the reason, and SHALL NOT call the
model.

#### Scenario: bwrap missing
- **WHEN** bwrap is not on the PATH
- **THEN** the run returns `sandbox-unavailable` and the model is never called

### Requirement: The gate canary runs inside the same sandbox
The gate canary for a sandboxed run SHALL run through the same sandbox as
the run.

#### Scenario: Canary sees the run's mounts
- **WHEN** the sandbox hides the gate's code by mistake
- **THEN** the canary reports the gate not live and the run does not start

#### Scenario: Hidden policy still fails closed
- **WHEN** the sandbox hides the gate's policy file
- **THEN** the gate still denies the canary's push, so the canary reports live and the run's external writes stay denied
