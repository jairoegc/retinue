## ADDED Requirements

### Requirement: A session's shell commands run in its own org's box
For an org in the instance's session sandbox list, each shell command of an
interactive session SHALL run inside a bubblewrap sandbox chosen by the
session's recorded folder, never by the command's folder. Only the session's
folder, its worktree's git folder, its agent's granted folders and a private
temporary folder SHALL be writable. Other orgs' folders SHALL NOT be visible.
A command whose session has no record SHALL be refused.

#### Scenario: Another org by working folder
- **WHEN** a session of org A runs `cat` with its working folder set to a repo
  of org B
- **THEN** the command fails and prints nothing from that repo

#### Scenario: Work in a worktree
- **WHEN** a dev task session edits, tests and commits in its worktree
- **THEN** the commands succeed

#### Scenario: Unknown session
- **WHEN** a command arrives with a session id that has no record
- **THEN** it is refused with that reason and does not run

#### Scenario: Org not in the list
- **WHEN** an org is not in the list
- **THEN** its commands run as before and the doctor names it as not boxed

### Requirement: File tools stay inside the session's org
For an org in the list, a file tool (read, edit, write, glob, grep) SHALL be
refused when its resolved path lies outside the session's org, its grants and
the shared read-only folders, or when it is a parent folder of another org.

#### Scenario: A symlink to another org
- **WHEN** a session reads a link in its repo that points to another org's file
- **THEN** the read is refused

#### Scenario: Search from the repo root
- **WHEN** a session runs grep on the folder that holds every org
- **THEN** it is refused, naming the session's own org folder

### Requirement: Secrets are hidden by access, not by command text
A boxed command SHALL find the secrets store, SSH keys, git and GitHub logins,
OpenCode accounts, front-end stores, the engine's state and the repo files
that match the policy's secret patterns empty or missing, however the command
names them.

#### Scenario: Glob and recursive search
- **WHEN** a boxed command runs `cat .en*` or `grep -r <value> .` in a repo
  with an `.env` file
- **THEN** the secret does not appear in the output

### Requirement: An approved command runs with its logins, once
A shell command the operator approved SHALL run with the git, SSH and GitHub
logins visible, only for that exact text in that session, and only once.

#### Scenario: Approved push
- **WHEN** the operator approves a push on its card
- **THEN** the push reaches the remote, and the next command sees no logins

#### Scenario: A different command
- **WHEN** a session runs another push after one was approved
- **THEN** it has no logins, and the gate asks again

### Requirement: A session command that cannot be boxed does not run
For an org in the list, when the box cannot be built the command SHALL be
refused with the reason and SHALL NOT run outside it.

#### Scenario: bwrap missing
- **WHEN** bwrap is not available
- **THEN** the shell tool returns the reason and the command never runs
