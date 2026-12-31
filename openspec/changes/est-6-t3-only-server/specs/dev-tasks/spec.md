## MODIFIED Requirements

### Requirement: A dev task is a background session the operator can follow
Each dev task SHALL run as a front-end thread in its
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
- **THEN** the task's session is continued if the engine still has its record,
  and otherwise a new session opens in the same worktree
