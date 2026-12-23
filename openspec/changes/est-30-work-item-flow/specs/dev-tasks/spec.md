## ADDED Requirements

### Requirement: A dev task may start from a work item
`devtask.py start` SHALL accept `--item <KEY> --slug <slug> --type <type>` in
place of a branch name, and SHALL then build the branch and the OpenSpec
change as `work-item-flow` says. The task's record SHALL keep the key, and
`devtask.py list` SHALL show it.

#### Scenario: Task for a ticket
- **WHEN** a task starts with `--item EST-40 --slug fix-wake --type fix`
- **THEN** its worktree is on `fix-EST-40-fix-wake`, it holds the change
  `est-40-fix-wake`, and `list` shows `EST-40`

#### Scenario: Both forms given
- **WHEN** a task starts with a branch name and `--item`
- **THEN** it is refused and nothing is created
