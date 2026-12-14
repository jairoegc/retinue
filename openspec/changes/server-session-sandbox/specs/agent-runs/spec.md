## ADDED Requirements

### Requirement: A server session's shell commands run inside an OS sandbox
When the instance's session sandbox switch is on, each shell command run by a
session on the OpenCode server SHALL run inside a bubblewrap sandbox with a
read-only root. Only the session's folder, its agent's granted folders, the
engine state folder and a private temporary folder SHALL be writable, and
the same credential paths a headless run hides SHALL be hidden.

#### Scenario: A rewritten push from a dev task lands nothing
- **WHEN** a dev task session runs `eval "git push origin HEAD:x"` without an approval
- **THEN** the push fails and the remote is unchanged

#### Scenario: Work in the worktree still succeeds
- **WHEN** a dev task session edits, tests and commits in its worktree through the shell
- **THEN** the commands succeed

#### Scenario: Switch off
- **WHEN** the switch is off
- **THEN** commands run as before and the doctor reports the session sandbox as off

### Requirement: An approved command runs with its credentials
A shell command that matches an approval the operator gave for that exact
text SHALL run with the git and GitHub CLI credentials visible. No other
command SHALL see them.

#### Scenario: Approved push
- **WHEN** the operator approves a push on its card and the session retries the identical command
- **THEN** the push succeeds

#### Scenario: Next command after the approved one
- **WHEN** the same session then runs `cat ~/.git-credentials`
- **THEN** it reads nothing

### Requirement: A command that cannot be sandboxed does not run
When the switch is on and the sandbox for a command cannot be built, the
command SHALL be refused with the reason and SHALL NOT run unsandboxed.

#### Scenario: bwrap missing
- **WHEN** bwrap is not installed and a session runs `ls`
- **THEN** the call is refused with a message naming the sandbox
