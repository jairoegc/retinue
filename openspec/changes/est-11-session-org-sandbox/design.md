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

## Spike results (2026-12-28, OpenCode 2.6.7)

Stub model, temporary HOME, two fake orgs, a probe plugin and a minimal
wrapper set as `shell`.

| Case | Result |
|---|---|
| record written before the first command, from the `context` hook | yes |
| child and grandchild sessions inherit the first folder through `parentID` | yes |
| real Claude login and a real reply inside the outer box, both accounts (operator) | yes |
| `workdir` in another org; symlink into it; `../..` | not reachable |
| background command; command that exceeds its timeout | stays boxed |
| `session.move` to another org, then a command | box stays in the first org |
| listing cost, largest repo (about 27,000 files) | under 0.1 s per walk |

- The wrapper gets `-c <command>` and the call's `workdir` as its directory.
  It must change to a folder inside the box when `workdir` is outside.
- `session.get` gives the folder as `location.directory`.
- A moved session keeps working in its first folder and cannot read the new
  one. Say so in the refusal, or refuse the move.
- A shell command typed by the operator before any model call has no record
  and would be refused. Check this when building the plugin.
- No cache is needed for the secret file list (D5).

## Built in 2.1 (`sandbox.session_box`)

- The whole repo root is hidden and the session's org is bound back read-only;
  writable folders go on top, hides and file masks last.
- Installed dependencies (`node_modules`, `.venv`, `venv`) are not scanned:
  they carry public certificates that tools need.
- The org scan is about 0.1 s warm on the largest org (1.7 s cold).
- `shared` is needed for the instance's own files: `workflow.py` and other
  engine commands read them, and they live in another org's folder.

## Built in 2.2 (`bin/session_shell.py`)

- Records: `<state>/session-boxes/<session id>.json` with `folder`.
- With any org in `services.gate.session_sandbox`, a session with no record is
  refused, whatever its org would be.
- Shared read-only: the instance's `instance.json` and `roster.json`. They
  name every org's agents. Roles and manifests stay hidden, so engine commands
  that load the whole instance fail in a box; `workflow.py` reads only the two
  files (`instance.org_record`).
- The Claude logins' credential files are masked too: the provider reads them
  itself, a command never needs to.
- A folder in no org (the home, the repo root) is not boxed.

## Built in 2.3 and 2.4, and what end to end showed (2026-12-28)

- A repo's `opencode.json` overrides `shell` and can remove plugins. Both are
  now set in `OPENCODE_CONFIG_CONTENT`, which outranks it.
- File tools and the session's temporary folder: `/tmp/opencode/<session>` is
  `/tmp` for its commands.
- Stub model, two synthetic orgs: the other org is not reachable from the
  shell, `workdir`, `read`, `grep`, a subagent or after `session.move`; the
  same script with nothing boxed reads it.
- Not proven end to end: a file read inside Code Mode after its card. The
  plugin hook fires for calls inside Code Mode (spike, with `session.move`).

## Open: a repo's config can still run code (measured 2026-12-28)

A plugin in `.opencode/plugins` or listed by the repo runs inside the OpenCode
process, and a local MCP server it declares runs as its own process. Neither
asks for a card, and neither is inside a box. Until this is closed, the box
separates orgs from an agent's tool calls, not from a repo whose config is
hostile or was written by one.

## Repo config, closed in part (2026-12-28, operator agreed)

- Plugins: the engine's env lists `-*`, `opencode.*`, then its own, so a
  repo's plugins never load. Real turns on the subscription still work, and
  the org's MCP servers still load.
- Disabling project config (`OPENCODE_DISABLE_PROJECT_CONFIG`) closes all of
  it and was rejected: it also drops the org's MCP servers.
- Local MCP servers of a repo still run. The doctor (`repo-config`) names the
  ones not in `local_mcp`; a boxed session cannot edit an existing config.
  A command can still create a new one: the doctor reports it.

## Built in 2.5 (gate 0.3.6)

- The gate writes `released-commands/<sha256(session, command)>` when an
  approval is consumed for a shell command; the wrapper takes it, once, within
  5 minutes. The shell receives the command byte for byte (measured).
- A command inside a Code Mode payload that was approved as a whole leaves no
  note: it runs without logins.

## Open: reads that need a login

Every remote is HTTPS with git's stored credential, hidden in the box, and a
`fetch` or `pull` raises no card. In a boxed session they fail on a private
repository until this is decided (before 3.4).

## Reads that need a login: decided

The operator chose a read-only fine-grained token per org
(`~/.config/<product>/box-tokens/<org>`), shown only to that org's boxes and
used by git and `gh`. An approved command gets the real login instead.

## Evasions (3.2), each with an unboxed control

Windows drive, a copied Windows program (also with a guessed interop socket),
user systemd, Docker socket, another org by path and through /proc, nested
bwrap: all reached unboxed, none boxed. Name resolution works boxed. Local
Engram, OpenCode and Docker TCP ports: none answered on loopback; the network
itself stays open.
