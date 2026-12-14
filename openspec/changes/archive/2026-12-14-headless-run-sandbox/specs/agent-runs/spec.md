## ADDED Requirements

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
