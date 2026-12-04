# dev-tasks Specification

## Purpose
Development tasks run in a recruited repo's developer agent: each task has its
own worktree and branch, runs as a background session the operator can
follow, and keeps local work free while anything that leaves the machine
waits for the operator's approval. Copilot tasks follow the same rules.

## Requirements

### Requirement: A dev task runs in its own worktree and branch
`devtask.py start <agent> "<title>" "<task>" <branch>` SHALL create a git
worktree of the agent's repo on `<branch>`, branched from the base the
org declares, or the repo's default branch when the org declares none. The
worktree SHALL be created outside the repo's own tree. A branch or
worktree that already exists SHALL be refused, never reused silently.

#### Scenario: Feature for a ticket
- **WHEN** the orchestrator starts a task on branch `feat-ABC-123-batch-ocr`
- **THEN** a worktree on that branch exists next to the repo, branched
  from the org's base branch, and the operator's own checkout is untouched

#### Scenario: Branch already exists
- **WHEN** the branch name is already in use
- **THEN** the start is refused, naming the branch and its worktree

### Requirement: A dev task is a background session the operator can follow
Each dev task SHALL run as a session on the OpenCode server in its
worktree, named `<agent>: <title>`, so it is visible and answerable from
the phone. It SHALL start from the instance's dev-task prompt: the repo's
senior developer and owner, following its company's context and
lifecycle, working until done or blocked. It SHALL end with a summary of
what changed, what was tested, what needs the operator, and one push
line.

#### Scenario: Task finishes
- **WHEN** the agent has committed its work and the tests pass
- **THEN** the session reports branch, commits and test result, and the
  operator gets a notification

#### Scenario: Task is blocked
- **WHEN** the agent needs a decision or an approval
- **THEN** it says so in the session and stops, and the operator can
  answer there

#### Scenario: Worktree gets the org's rules and the gate
- **WHEN** a dev task's session opens in a worktree next to the repo
- **THEN** it loads the repo's org rules and the gate plugin, with no gate
  settings written into the worktree

#### Scenario: Reopen
- **WHEN** the operator reopens a dev task
- **THEN** the task's server session is continued if the server still holds it,
  and otherwise a new server session opens in the same worktree

### Requirement: Local work is free, leaving the machine is not
A dev task SHALL be free to edit, test and commit on its own branch
without approval. It SHALL NOT push, open or change a pull or merge request, or transition
a ticket without the operator's `approve <id>` for that exact call.

#### Scenario: Agent wants to open a PR
- **WHEN** the agent runs the command to open a pull request
- **THEN** the gate blocks it with a draft id, and the call runs only
  after the operator approves that id

### Requirement: Tasks are tracked and cleaned up safely
The orchestrator SHALL record each dev task (agent, title, branch,
worktree, session, state) in a state file it owns. `devtask.py list`
SHALL show them. `devtask.py close <task>` SHALL remove a task's worktree
only when its branch is merged into the base, or when the operator
confirms discarding it. It SHALL never delete an unmerged branch on its
own.

#### Scenario: Close an unmerged task
- **WHEN** close is asked for a task whose branch is not merged
- **THEN** it refuses, naming the unmerged commits, unless the operator
  confirmed discarding them

### Requirement: A dev task may run on Copilot
`devtask.py start` SHALL accept `--provider copilot`. A Copilot task SHALL run
headless in the task's worktree on the task's branch, SHALL be capped in AI
credits, and SHALL return the diff of its commits and a summary of what it
changed and tested. It SHALL NOT be a server session. It SHALL be
refused when the roster records no Copilot approval for the repo's org.

#### Scenario: Approved org
- **WHEN** the orchestrator starts a task with `--provider copilot` on a repo
  whose org the roster approves for Copilot
- **THEN** Copilot runs in the task's worktree and the operator receives the
  diff and summary

#### Scenario: Org not approved
- **WHEN** the repo's org has no Copilot approval in the roster
- **THEN** the start is refused naming the org, and no worktree or Copilot
  process is created

#### Scenario: Gate hooks cannot load
- **WHEN** the gate's hooks are missing from the Copilot task's worktree
- **THEN** the start is refused and no Copilot process runs

#### Scenario: Credit cap reached
- **WHEN** a Copilot task reaches its credit cap
- **THEN** it stops, keeps its commits so far, and reports that the cap ended it

### Requirement: A Copilot task cannot leave the machine
A Copilot task SHALL NOT push, open or change a pull or merge request, or
transition a ticket. The same `approve <id>` rule as any dev task SHALL apply
to those calls, made by the orchestrator after the operator reviews the diff.

#### Scenario: Copilot tries to push
- **WHEN** the Copilot agent calls `git push`
- **THEN** the call is blocked and nothing reaches the remote
