# provider-routing Specification

## Purpose
Which provider runs the swarm's worker tasks, under recorded approvals and budget, with the subscription as fallback.

## Requirements

### Requirement: Cheaper providers serve the swarm's workers only
Providers other than the Claude subscription SHALL run only headless work:
The swarm's worker tasks, delegated runs of agents that are not
phone-reachable, and dev tasks started with an explicit provider. They SHALL
never run a phone-reachable agent.

#### Scenario: Bulk summary
- **WHEN** the orchestrator has a bulk task in a class allowed for Copilot
- **THEN** the swarm runs it in a Copilot CLI worker session and returns the result to the orchestrator

#### Scenario: Dev task on Copilot
- **WHEN** the operator asks for a dev task on Copilot
- **THEN** it runs as a headless Copilot task in the dev task's worktree, and no phone-reachable agent runs on Copilot

#### Scenario: Phone-reachable agent
- **WHEN** an agent is reachable from the phone
- **THEN** it runs on the Claude subscription whatever provider the roster approves for its org

### Requirement: Provider approval is recorded per data class
A provider other than the Claude subscription SHALL be enabled for an org
and a data class only when the roster records that approval, with the
classes, who approved it and when. For Acme content the CTO's approval
of the provider SHALL be recorded as well. A provider with no record is
approved for nothing.

#### Scenario: Missing approval
- **WHEN** a task names a provider with no recorded approval for its org and class
- **THEN** the fallback requirement applies and the task does not reach that provider

#### Scenario: Approval for one org only
- **WHEN** a provider is approved for org `personal` but not for org `acme`
- **THEN** an `acme` task cannot use it, whatever the class

### Requirement: Provider spend stays inside the operator's budget
An org's record SHALL name the account its sessions use and the ordered list of
providers it may use, and a session SHALL run only on a provider in that list.
Corporate providers SHALL appear only in corporate orgs' lists. The ledger
SHALL keep recording spend per provider and per org.

#### Scenario: A corporate org
- **WHEN** a session starts in an Acme repo
- **THEN** it may choose Copilot, the corporate subscription or a free model,
  and a personal-only provider is refused with a reason

#### Scenario: A personal org
- **WHEN** a session starts in `personal` or `thirdparty`
- **THEN** the free gateway is first, and the corporate providers are refused

#### Scenario: A folder in no org
- **WHEN** a session starts outside every org
- **THEN** only the free gateway and the personal subscription are allowed

#### Scenario: Personal task near the budget
- **WHEN** a personal task arrives and personal credits this month have
  reached the personal threshold
- **THEN** it runs on the subscription instead

#### Scenario: A summoned session spends
- **WHEN** a summoned session on a paid provider runs for an afternoon
- **THEN** the ledger records the delta within one tick, and the next summon of
  that provider sees the new total

#### Scenario: A session opened by hand
- **WHEN** the operator opens a session in the UI and prompts it
- **THEN** the gate records the provider and model it saw, and the next tick
  books its spend under them

#### Scenario: The session is restarted
- **WHEN** the recorder restarts or the server restarts
- **THEN** no spend is counted twice, because the ledger receives deltas from a
  state file with one owner

#### Scenario: The subscription
- **WHEN** a session runs on the subscription login
- **THEN** no ledger entry is written for it, because that provider is unmetered
  and zero-valued entries would bury the paid ones

#### Scenario: Delegation
- **WHEN** a task is delegated without naming a provider
- **THEN** the first available provider in the org's order is used

### Requirement: Switching provider is configuration only
Moving a task class between providers SHALL require editing only the
roster and the host's local, uncommitted environment file.

#### Scenario: Move to the local model
- **WHEN** the operator points a task class at the local model in the
  roster
- **THEN** the next task of that class runs there with no code change

### Requirement: Usage is measured before phase 2
Phase 1 SHALL record subscription usage per agent so phase 2 is justified
by measured cost.

#### Scenario: Deciding phase 2
- **WHEN** the operator considers enabling the swarm
- **THEN** per-agent usage from phase 1 is available

### Requirement: A task runs only where its data class is allowed
A task SHALL run on a provider only if the task's data class is among the
classes approved for that provider and the task's org. The Claude
subscription SHALL stay approved for every class. A class a provider's
record does not list SHALL be treated as not allowed. The `secret` class
SHALL be approved only for the Claude subscription and the local model.

#### Scenario: Personal content on DeepSeek
- **WHEN** a task of class `personal` for the operator's own org whose DeepSeek approval lists `personal`
- **THEN** the task may run on DeepSeek

#### Scenario: Client content on DeepSeek
- **WHEN** a task of class `client` for an org whose DeepSeek approval does not list `client`
- **THEN** the task is not sent to DeepSeek

#### Scenario: Secret content
- **WHEN** a task of class `secret` has the local model and DeepSeek in its priority order
- **THEN** it may run on the local model and never on DeepSeek

### Requirement: Providers are tried in a priority order
The roster SHALL hold a default priority: the local model, DeepSeek,
Copilot, Codex, then the Claude subscription. A task SHALL go to the first
provider, in its agent's own list if it has one, that is allowed for its
class and org, approved, available and inside budget, and skip the rest. A
provider is available when it has no health URL or its health URL answers.
If
none qualifies the task SHALL be blocked and reported to the operator.

#### Scenario: Cheapest allowed provider first
- **WHEN** a `public` task for the operator's own org arrives and the local model is up
- **THEN** it runs on the local model

#### Scenario: Local model down
- **WHEN** the local model is unreachable and DeepSeek is allowed for the task's class and org
- **THEN** the task runs on DeepSeek

#### Scenario: Client content with the local model down
- **WHEN** a `client` task finds the local model down, and DeepSeek, Copilot and Codex do not list `client`
- **THEN** the task runs on the Claude subscription

#### Scenario: Acme task
- **WHEN** an `acme` task arrives and the Claude subscription is available and inside budget
- **THEN** it runs on the Claude subscription, since Acme's order is the subscription, Acme's own Copilot seat, then the local model (operator, 2026-11-27), and never on DeepSeek or Codex

#### Scenario: Acme task with the subscription unavailable
- **WHEN** the same `acme` task finds the subscription unavailable or out of budget
- **THEN** it runs on Acme's own Copilot seat if allowed, otherwise on the local model when it serves the tier, the CTO's approval of it is recorded and it is up, and never on DeepSeek or Codex

#### Scenario: Nothing qualifies
- **WHEN** no provider in the order is allowed and available for the task
- **THEN** the task is blocked and the operator is told its class and org

### Requirement: A Copilot seat serves only its org
A Copilot seat approved for one org SHALL NOT serve another org's task.

#### Scenario: Seat of another org
- **WHEN** an `acme` task reaches the Copilot step
- **THEN** it does not use the operator's personal Copilot seat

### Requirement: The roster's provider records follow the policy
The roster SHALL record each provider's approvals per org with known data
classes, who approved and when; the `secret` class SHALL appear only for the
local model. The default priority SHALL list known providers once each and
end with the Claude subscription. An agent whose provider is not the Claude
subscription SHALL have an approval for its org and, if it declares data
classes, SHALL have each one approved. A phone-reachable agent SHALL run on
the Claude subscription.

#### Scenario: Client agent on DeepSeek
- **WHEN** an agent declares the class `client` and its provider is DeepSeek, approved for its org without `client`
- **THEN** the roster check reports that agent and the class

#### Scenario: Phone-reachable agent off Claude
- **WHEN** a phone-reachable agent names DeepSeek as its provider
- **THEN** the roster check reports it and says phone-reachable agents run on Claude

#### Scenario: Secret on a remote provider
- **WHEN** DeepSeek's approval for an org lists `secret`
- **THEN** the roster check reports it

#### Scenario: Order without the subscription
- **WHEN** the default priority does not end with the Claude subscription
- **THEN** the roster check reports the order

### Requirement: A run is refused when its agent breaks the policy
`delegate.py` and `spawn.py` SHALL refuse to run or open an agent whose own
roster record breaks the policy above, naming the reason. A roster problem
SHALL NOT stop the gate, the instance loader or any other agent.

#### Scenario: Delegating to a misconfigured agent
- **WHEN** the operator delegates to an agent whose provider has no approval for its org
- **THEN** the delegation is refused with the reason and nothing is run

#### Scenario: Other agents unaffected
- **WHEN** one agent's record breaks the policy
- **THEN** delegation to another agent and every gate hook work as before

### Requirement: Harness and model fields are checked
The policy checker SHALL reject an agent with any `harness` other than
`opencode`, including `claude`, an agent with neither a `model` nor a
`providers` list when the roster has no tiers, and an agent whose `model` prefix
is not the OpenCode provider mapped from its `provider` (`subscription` maps to
`claude-agent`, every other provider to itself). An agent on `subscription`
SHALL be accepted when its model is a `claude-agent` model.

#### Scenario: Model provider mismatch
- **WHEN** an agent's `provider` is `deepseek` and its `model` is `copilot/x`
- **THEN** the checker reports the mismatch with the agent id

#### Scenario: Claude through OpenCode accepted
- **WHEN** an agent's `provider` is `subscription` and its `model` is
  `claude-agent/sonnet`
- **THEN** the checker reports no problem for the harness and model

#### Scenario: Claude harness refused
- **WHEN** an agent's record names `harness: claude`
- **THEN** the checker reports the agent and says that `opencode` is the only
  harness

### Requirement: Model prices come from the roster and make costs real
The roster SHALL hold, per provider and model, prices in USD per million tokens
with an `as_of` date and a source. The engine SHALL apply them as each model's
`cost` in the OpenCode provider block. A model with no price SHALL be recorded
as unpriced, never as free.

#### Scenario: Priced model
- **WHEN** a model has input and output prices
- **THEN** a run reports a cost computed from the tokens it used

#### Scenario: Unpriced model
- **WHEN** a model has no price
- **THEN** its ledger entry has no cost and says it is unpriced

### Requirement: A ledger records OpenCode run spend
The engine SHALL append one entry per OpenCode run through `delegate`, and one
entry per spend delta of a session on the server, to a ledger, and SHALL
report the month's total per provider, counting only priced entries. The
subscription SHALL appear as unmetered. Each entry SHALL name its agent by
roster id or be marked unattributed, as the run-logs capability defines.

#### Scenario: Monthly report
- **WHEN** two priced runs on one provider happened this month
- **THEN** the report shows their summed cost for that provider

#### Scenario: A summoned session is booked to its agent
- **WHEN** a summoned session on a paid provider spends
- **THEN** its ledger entry names the summoned agent's roster id, not its
  session title

### Requirement: A monthly limit stops spend before a run
When a provider's record has `monthly_limit_usd` and this month's priced total
has reached it, a run on that provider SHALL be refused with the reason and
SHALL NOT be rerouted.

#### Scenario: Limit reached
- **WHEN** the month's total for a provider equals its limit
- **THEN** delegate refuses the run naming provider, total and limit

### Requirement: One table maps roster and OpenCode provider ids
The engine SHALL map roster provider ids to OpenCode's ids in one table, and
SHALL refuse a provider it cannot map with a reason naming both ids.

#### Scenario: Copilot
- **WHEN** an approved Copilot session starts
- **THEN** roster `copilot` resolves to OpenCode `github-copilot`

#### Scenario: The free gateway
- **WHEN** a session picks a free model
- **THEN** roster `free` resolves to OpenCode `opencode`

### Requirement: Each provider names its models per tier
Every provider in the roster SHALL name its `smart`, `standard` and `fast` models
as ordered lists, and a model named there SHALL be one the provider actually
offers.

#### Scenario: A tier with no model
- **WHEN** a provider lists no model for a tier
- **THEN** that provider is skipped for that tier, and the doctor reports it

#### Scenario: An invented model
- **WHEN** a provider names a model it does not offer
- **THEN** the doctor is red and names both the provider and the model

### Requirement: An agent's provider list narrows its org's
An agent record MAY carry `providers`: a non-empty ordered list of roster
provider ids. It SHALL be a subset of the agent's org list with no repeats,
and SHALL decide the walk order for that agent. A record without it SHALL use
the org's order. Naming a provider the org does not list SHALL be a problem, so
an agent can never widen what its org approved.

#### Scenario: A subset in a new order
- **WHEN** an agent of an org listing `subscription, copilot, free, deepseek`
  names `["subscription", "copilot", "free"]`
- **THEN** the checker reports no problem and the walk visits those three, in
  that order

#### Scenario: A provider outside the org's list
- **WHEN** an agent names a provider its org does not list
- **THEN** the checker reports it, naming the agent and the provider

#### Scenario: A Claude Code agent naming another provider
- **WHEN** an agent with `harness: claude` names `["copilot"]`
- **THEN** the checker reports the record for its harness, since `claude` is no
  longer accepted, whatever providers it names

#### Scenario: An empty or repeated list
- **WHEN** an agent's `providers` is empty or names one provider twice
- **THEN** the checker reports the shape with the agent id

### Requirement: The local model is a routable provider
The roster's `local` provider SHALL be mapped to an OpenCode provider id in
the engine's one mapping table and SHALL carry an OpenAI-compatible
OpenCode block that points at the loopback server, the models it serves,
and each model's context and output limits. A tier the local model does not
serve SHALL list no model, so the walk skips `local` for that tier.

#### Scenario: Fast-tier delegation
- **WHEN** a task is delegated at tier `fast` for an org whose list starts with `local`, and the local model is up
- **THEN** it runs on `local/gpt-oss-20b`, and the run log names that provider and model

#### Scenario: Standard-tier delegation
- **WHEN** a task is delegated at tier `standard` for the same org
- **THEN** `local` is skipped because it lists no `standard` model, and the next provider in the org's order serves it

### Requirement: A provider with a health URL is skipped when down
A provider record MAY carry a `health` URL. Before a run, delegation and
spawn SHALL probe it with a timeout of a few seconds, and SHALL skip that
provider when the probe fails, saying which provider was skipped and why.
The walk SHALL then continue to the next provider. A provider without a
`health` URL SHALL be treated as available, as before.

#### Scenario: Local server stopped
- **WHEN** a `fast` task arrives for an org whose list is `local, free, deepseek, copilot, subscription` and the local server does not answer
- **THEN** the run goes to the next provider that serves `fast`, and the output says `local` was skipped because its health check failed

#### Scenario: Local server up
- **WHEN** the health URL answers
- **THEN** the walk does not skip `local`

### Requirement: Local runs cost nothing and are recorded
The local model's prices SHALL be recorded as zero, with an `as_of` date
and the source "runs on the host", so its runs are priced rather than unpriced.
The ledger SHALL record local runs, so their share of the work is visible.

#### Scenario: Monthly report
- **WHEN** ten local runs happened this month
- **THEN** the report lists `local` with ten runs and a cost of 0

### Requirement: The swarm's bulk classes can run on the local model
The swarm SHALL be able to run a task class on the local model through its
OpenAI-compatible API, with the same output contract as its other workers.
When the local model is down, the swarm SHALL fall back as it does for an
exhausted provider, and SHALL say so.

#### Scenario: Summarize on local
- **WHEN** the roster points `summarize` at `local` and the swarm summarizes three files
- **THEN** each file is summarized by the local model and no Copilot credit is spent

#### Scenario: Local down during a swarm run
- **WHEN** the local server stops answering mid-run
- **THEN** the remaining files go to the fallback provider and the result names which files ran where

### Requirement: The caller's org has a say in the provider
When a run or a session is started from a folder of one org for an agent of
another, a provider SHALL serve it only if both orgs allow it: it is in the
caller's org list too, it is not Copilot, and for the subscription both orgs
use the same Claude login. A target in the orchestrator's org is exempt from
the login rule. When none qualifies it SHALL be refused with the reason. A call
from the orchestrator's org, or from no org, SHALL NOT be restricted.

#### Scenario: Corporate text to a personal agent
- **WHEN** a session in a corporate org delegates to a personal agent
- **THEN** it may run on the local model and never on DeepSeek, the free
  gateway or the personal Claude login

#### Scenario: A review by the hub
- **WHEN** a corporate session delegates to the gate, in the orchestrator's org
- **THEN** it may run on the subscription

#### Scenario: The orchestrator delegates
- **WHEN** the orchestrator delegates to an agent of any org
- **THEN** the target's own org list decides, as before
