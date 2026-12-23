# Design

## Context

Measured on 2026-12-23 with fake secrets, OpenCode 2.2.7:

- The whole process runs inside bwrap, and `serve` answers.
- `shell` accepts a wrapper, and a second bwrap nests inside the first. It
  costs about 7 ms more per command.
- A box chosen by the command's folder does not separate orgs: a session in
  org A read org B by passing `workdir`.
- `OPENCODE_SESSION_ID` reaches the shell.

The earlier draft had the plugin rewrite each command. The `shell` setting
replaces that: it needs no change to the command, so the card shows the
original text.

## Decisions

### D1. The session decides the box
The plugin writes one record per session when it starts: session id, folder,
agent and org. The wrapper reads the record for `OPENCODE_SESSION_ID`. A
child session gets its parent's record. No record means no command. The
records sit in the engine's state, which the inner box hides, so a command
cannot change its own.

### D2. Two layers, by who needs what
The outer box cannot hide git logins: an inner box can only hide more, never
bring back what the outer one hid, and an approved push needs them. So:

| Hidden in | What |
|---|---|
| outer box | `~/.secrets` and any store no approved action uses |
| inner box, always | OpenCode accounts, front-end stores, engine state, other orgs |
| inner box, unless approved | `~/.ssh`, git credentials, GitHub login |

File tools reach none of these: the path check (D3) refuses them.

This corrects the brief (section 10), which put SSH and git logins in the
outer box.

### D3. File tools: allow by path
The plugin resolves the tool's path field, symlinks included, before the tool
runs. It allows the session's org folder, its grants and a short list of
shared read-only folders, and refuses the rest. Glob and grep are checked on
their base folder. This is a check on a structured field, not on text.

It lives in the engine's plugin, not in the gate: orgs come from the
instance, and the gate is optional.

### D4. Approved commands
When a card releases a shell command, the gate writes a one-use record:
session, hash of the exact text, time. The wrapper consumes a match and
leaves the logins visible for that command. No match means the normal box.

### D5. Repo secrets
The plan lists secret files by the gate policy's own patterns each time a
command starts, so a new file is hidden from the next command. If listing
costs too much in large repos, the list is cached for a few seconds (task
1.4 measures it).

### D6. Fail closed, per org
The switch is `services.gate.session_sandbox`, a list of orgs. For those
orgs, a box that cannot be built refuses the command and says why.

## Rejected

- One OpenCode per org: does not scale with orgs.
- `opencode-sandbox` (community plugin): covers only the shell and has one
  policy per process.

## Risks

- [A session changes folder with `session_move`] → the record keeps the
  first org; a move to another org is refused (task 1.2).
- [Tests that need a repo's `.env`] → the org can list an exception per
  repo; the operator writes it.
- [An OpenCode upgrade changes `shell` or the session variable] → the canary
  runs one boxed command before a version is adopted.

## OpenCode 2.6.7 (measured in EST-29)

- `OPENCODE_SESSION_ID` reaches the shell, as in 2.2.7.
- A foreground shell call moves to the background after at most 10 minutes:
  the boxed command must keep its box then.
- Subagents run in the background and nest two levels: record every
  descendant session, not only direct children.
- Plugins load in the background: an unknown session stays refused, and the
  rollout proves the first call after a server start is gated.
