# Proposal

Status: proposed for the future, not scheduled (operator, 2026-12-14).

## Why

`headless-run-sandbox` (archived 2026-12-14) puts delegations, scheduled
checks and routines inside bubblewrap, so a rewritten `git push` lands
nothing. Server sessions still run unsandboxed: the sessions the operator
opens, summoned and mailed agents, and dev tasks (`devtask.py start` opens
them on the server). Dev tasks hold the widest shell grants of any agent and
run for hours, so the text-only gate stands alone exactly where
an agent does the most.

The whole server can't go in one sandbox. It is long-lived, hosts every
session in every folder, and the operator's own sessions have to push once
a card is approved.

## What Changes

- Each shell command a server session runs starts inside a bubblewrap
  sandbox built for that session, with the same mount plan headless runs
  use:
  - a read-only root;
  - writable: the session's folder (a dev task's worktree), the agent's
    granted folders, the engine state folder, and a private `/tmp`;
  - hidden: the same credentials list (secrets store, `~/.ssh`, git
    credentials, the GitHub CLI login, front-end stores, other accounts).
- A command the operator approved on a card (a push, `gh pr create`) runs
  with the credentials it needs visible, and only that exact command.
- Write and edit tools run in the server process, not in a shell. They stay
  guarded by the gate's path-based write grants; this change doesn't cover
  them.
- Fail closed: when the per-command sandbox can't be built, the command is
  refused with the reason, and it doesn't run unsandboxed.
- An instance switch, `services.gate.session_sandbox`, off until dev tasks
  are replayed under it. The doctor reports it the same way it reports the
  headless switch.

## Capabilities

### New Capabilities

### Modified Capabilities
- `agent-runs`: server sessions run their shell commands sandboxed;
  approved external writes run with credentials.

## Impact

- The OpenCode plugin side of the gate: a shell command is rewritten to its
  sandboxed form before it runs. A spike must first prove the plugin hook
  can do this reliably.
- `bin/sandbox.py`: the mount plan for a session, built from the session's
  agent, folder and grants.
- `bin/devtask.py`, `bin/spawn.py`: the session's agent and folder must be
  known to the plugin at command time.
- `bin/doctor.py`, `instance.example`.
- Risk: a dev task that writes outside its worktree through the shell today
  will fail. Replay real dev tasks before the switch goes on.
