## ADDED Requirements

### Requirement: An org declares its workflow
An org record MAY carry `workflow` with its tracker status for each stage
(`selected`, `in_progress`, `freeze`, `qa`, `refactor`, `ready`,
`released`), its release branches in order, where its official docs live, and
an optional guide. A malformed `workflow` SHALL fail loading and name the
field. An org without one SHALL work as before.

#### Scenario: Docs in the repo
- **WHEN** an org declares `docs.kind: repo` and no folder
- **THEN** its official docs location is each repo's `docs/`

#### Scenario: Unknown stage
- **WHEN** an org declares a stage name outside the list
- **THEN** loading fails naming the org and the stage

### Requirement: One key names the branch, the change and the commits
Work started from an item SHALL use its key in the branch
(`<type>-<KEY>-<slug>`, key in uppercase), in the OpenSpec change
(`<key>-<slug>`, lowercase) and at the start of each commit message. The key
SHALL be given by the caller. The engine SHALL refuse a key with the wrong
shape, or whose prefix is not one of the teams the org's tracker lists, and
SHALL NOT invent one.

#### Scenario: Names from an item
- **WHEN** work starts for `ABC-123` with slug `retry-sync` and type `feat`
- **THEN** the branch is `feat-ABC-123-retry-sync` and the change is
  `abc-123-retry-sync`

#### Scenario: A team the org does not have
- **WHEN** work starts for `ABC-9` in an org whose tracker lists only `EST`
- **THEN** it is refused, naming the valid prefixes, and nothing is created

#### Scenario: Org without a tracker
- **WHEN** work starts in an org that declares no tracker, with a slug and no key
- **THEN** the branch is `feat-<slug>` and the change is `<slug>`

### Requirement: Starting work creates the branch and the change together
Starting a change from an item SHALL create the branch from the org's
integration branch and an OpenSpec change on it. When either already exists,
nothing SHALL be created. A spike SHALL create a branch and no change.

#### Scenario: The change name is taken
- **WHEN** the change folder already exists on the integration branch
- **THEN** the start is refused and no branch is left behind

#### Scenario: Spike
- **WHEN** work starts with type `spike`
- **THEN** a branch exists and no OpenSpec change is created

### Requirement: Open work is listed with its stage
The engine SHALL list, without a model and without calling the tracker, each
open branch and change of a repo with its key and the stage that git and
OpenSpec show. When the caller gives the item's tracker status, a status that
does not match that stage SHALL be reported as a mismatch. Work without a key
SHALL be listed as having no item.

#### Scenario: Merged but not released
- **WHEN** a branch is merged to the integration branch and to `stage`, and not
  to the last release branch
- **THEN** its stage is `ready`, and the line names `stage` as reached

#### Scenario: Tracker ahead of the work
- **WHEN** the caller passes status `QA` for an item whose change has open tasks
- **THEN** the line shows the mismatch and names the open tasks

### Requirement: QA is the review of the pull request to the integration branch
The flow SHALL place QA on the open pull request from the feature branch to the
integration branch. A failed QA SHALL move the work to `refactor` on the same
branch and pull request, and back to `qa` when it is fixed, with no limit on
the rounds.

#### Scenario: QA fails twice
- **WHEN** a pull request fails its review twice and passes the third time
- **THEN** the same branch, change and pull request were used throughout

#### Scenario: Integration QA fails in stage
- **WHEN** work already merged to the integration branch fails in `stage`
- **THEN** the item goes back to `refactor`, and its fix is a new branch from
  the integration branch with the same key

### Requirement: The change is archived in the pull request that ships it
The change SHALL be archived on the feature branch after QA passes and before
that pull request merges.

#### Scenario: Merge with an open change
- **WHEN** the branch's change is not archived and the caller asks whether it
  is ready to merge
- **THEN** the answer is no, naming the change

### Requirement: A release groups items and is versioned before production
A release SHALL carry one or more items from the integration branch through
`stage`, when the repo has it, to the last release branch. Its semver tag, and
its package or binary when the org declares one for the repo, SHALL exist
before the pull request to the last release branch merges. The engine SHALL
list the items of a release from the commits since the last final tag, and
SHALL name commits that carry no key.

#### Scenario: Three features in one release
- **WHEN** three items were merged to the integration branch since `v1.3.0`
- **THEN** the release lists the three keys, ready for the pull request's text

#### Scenario: Candidate fails
- **WHEN** `v1.4.0-rc.1` fails the integration QA
- **THEN** the fix goes through the integration branch, the next candidate is
  `v1.4.0-rc.2`, and `v1.4.0` does not exist yet

#### Scenario: Production without a tag
- **WHEN** the caller asks whether a release with no final tag is ready for
  production
- **THEN** the answer is no and says the tag is missing

### Requirement: Released means in production with its version
Work SHALL count as `released` only when it is merged to the last release
branch and a final semver tag contains it. A candidate tag SHALL NOT count.
When the repo declares an artifact, the engine SHALL name it as something to
confirm.

#### Scenario: Tagged and not in production
- **WHEN** a final tag contains the work and the last release branch does not
- **THEN** its stage is `ready`

### Requirement: Sessions know their org's flow
A session in a repo whose org declares `workflow` SHALL receive a rule block
of at most 1 KiB with the names, the stages in the org's own words, the docs
location and the guide's path. Changing an item, opening a pull request and
publishing a page SHALL remain external writes.

#### Scenario: Two orgs, two vocabularies
- **WHEN** a session starts in a Jira org and another in a Linear org
- **THEN** each block names only its own org's statuses and branches
