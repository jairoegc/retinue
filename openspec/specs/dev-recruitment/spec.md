# dev-recruitment Specification

## Purpose
Recruiting a company repo into the retinue: the repo gets its own developer
agent and the gate hook, and the org's lifecycle is recorded only from the
operator's answer, never searched for.

## Requirements

### Requirement: Recruiting makes a repo its own senior developer
The orchestrator SHALL recruit a git repo under the instance's repo root
as a roster agent with id `<repo-name>@<org>`. When the repo holds a valid
`agent.json`, the entry SHALL take its role and defaults from the manifest
and its persona from the manifest's `persona` unless the cast has a card.
Otherwise the agent SHALL have role `developer` and no persona, and SHALL
act as the senior developer and owner of that repo, within its company's
context.

#### Scenario: Recruit a company dev repo
- **WHEN** the operator asks to recruit `~/repo/<org>/<repo>` and the repo
  has no `agent.json`
- **THEN** the roster has `<repo>@<org>` with role `developer`, and the
  repo can take dev tasks

#### Scenario: Recruit an agent repo
- **WHEN** the operator asks to recruit `~/repo/agents/expenses` and its
  `agent.json` is valid
- **THEN** the roster has `expenses@agents` with the manifest's role,
  defaults and gated scripts copied into its entry beside the operator
  keys (home, org); recruiting again refreshes only the copied keys

#### Scenario: Broken manifest
- **WHEN** the repo's `agent.json` has an unknown key
- **THEN** recruitment is refused, naming the key, and nothing is written

#### Scenario: Path outside the repo root
- **WHEN** the path is outside the repo root or isn't a git repo
- **THEN** recruitment is refused and nothing is written

#### Scenario: Invalid manifest
- **WHEN** the repo's `agent.json` is invalid
- **THEN** recruitment SHALL be refused, naming the error; it SHALL NOT fall
  back to `developer`

### Requirement: Recruiting writes only the gate into the repo
Recruitment SHALL write into the recruited repo only the gate's hooks,
merged into `.claude/settings.local.json`, and that file's entry in
`.git/info/exclude`. It SHALL keep every existing key and add no hook
twice. It SHALL refuse when the result would fail the delegation gate
check. `git status` SHALL show nothing new.

#### Scenario: Repo with existing local settings
- **WHEN** the repo already has local settings with its own permissions
- **THEN** they are kept, and the gate's hooks are added once

### Requirement: An org's lifecycle is asked for, never searched for
The orchestrator SHALL NOT scan repos for skills or lifecycle files. The
first time it recruits a repo of an org with no recorded answer, it SHALL
ask the operator to choose one:
- **the org has a lifecycle:** the operator gives the context repo path
  and the onboarding skill name
- **extend:** answered as not available yet
- **nothing**

It SHALL record the answer under the org in the instance, and reuse it for
later recruits in that org.

#### Scenario: Second repo of the same org
- **WHEN** a second repo of an org with a recorded lifecycle is recruited
- **THEN** the operator is not asked again

#### Scenario: Org with nothing
- **WHEN** the operator answers "nothing"
- **THEN** the repo is recruited without onboarding, and no skill, context
  file or onboarding is created

### Requirement: Company onboarding runs as the first dev task
When the org declares an onboarding skill, recruitment SHALL start the
repo's first dev task as that onboarding, run in the repo by the
company's own skill, so the repo is linked to the company's context and
learnings the company's way. Retinue SHALL NOT write the onboarding's
content itself.

#### Scenario: Recruit into an org with onboarding
- **WHEN** a repo of an org with onboarding skill `onboard-dev` is
  recruited
- **THEN** a dev task session opens in that repo whose task is to run
  `onboard-dev`, and the operator can follow and answer it from the phone
