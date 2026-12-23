# Proposal

Tracker: EST-11. Step 2 of the option A sequence, beside EST-30. Reworked
2026-12-23 from `server-session-sandbox`.

## Why

Delegated and scheduled runs start inside bubblewrap. Interactive sessions
do not, and they do most of the work. For them, secrets are protected only
by matching the text of a command. The spikes of 2026-12-23 showed the gap:
`cat .en*`, `cat *.pem` and `grep -r valor .` pass the secrets guard.

One OpenCode process serves every org. The operator wants to keep it that
way, because more orgs will come and a process per org does not scale. So
the boundary between orgs has to follow the session, not the process.

## What Changes

- **Outer box, around the OpenCode process.** Hides what no part of the
  process needs, such as `~/.secrets`.
- **Inner box, around each shell command.** OpenCode's `shell` setting runs
  our wrapper, which picks the box from the session, not from the command's
  folder:
  - writable: the session's folder, its worktree's git folder, the agent's
    granted folders and a private `/tmp`;
  - not mounted: other orgs' folders;
  - hidden: `~/.ssh`, git and GitHub logins, OpenCode accounts, front-end
    stores, the engine's state;
  - unknown session: refused.
- **Path check for file tools.** Read, edit, write, glob and grep run inside
  the OpenCode process. The engine's plugin resolves the path and refuses
  one that belongs to another org, or a parent folder that contains one.
- **An approved command runs with the logins it needs**, only that exact
  text, once.
- **Rollout per org.** The switch lists the orgs it applies to.

## Accepted limits

- Separation of file tools depends on our plugin, not on the operating
  system.
- A secret file created inside a repo after the command's box was planned is
  hidden only from the next command on.
- Hiding a repo's secret file also hides it from the app and the tests the
  agent runs there.
- The network stays open (`est-10-run-network-egress`, parked).

## Capabilities

### Modified Capabilities
- `agent-runs`: server sessions run boxed by session and org.

## Impact

- `bin/sandbox.py` (session plan), a shell wrapper, the engine's plugin
  (session record, path check), the wrapper that starts OpenCode, the doctor
  and `instance.example`.
- `retinue-gate`: leaves a one-use record when a card releases a shell
  command.
- The orchestrator's own folder is exempt until EST-32 retires it, because
  it delegates from its shell and reads every org.
