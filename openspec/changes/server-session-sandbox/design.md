# Design

## Context

The headless sandbox wraps the whole `opencode run` process, because one
run is one agent, one folder and one account. The server is one process for
every session, so the boundary has to be the shell command, not the
process. The gate's OpenCode plugin already sees every shell call before it
runs (it drafts external writes and records approvals), and the mount plan
builder in `bin/sandbox.py` is a pure function.

## Goals / Non-Goals

**Goals:**
- A text-evading push from any server session lands nothing unless the
  operator approved that exact command.
- Reuse the headless mount plan and hidden list, so the two can't drift.

**Non-Goals:**
- Sandboxing the server process, or MCP servers it starts.
- Write and edit tools (in-process; the write-grant guard covers them).
- Network control (`run-network-egress`) and provider keys
  (`provider-key-broker`).

## Decisions

### D1. Per-command wrapping in the plugin
The plugin rewrites the shell tool's command into
`bwrap <plan> -- bash -c '<original>'` before execution. Alternatives:
- wrap the whole server: blocks the operator's own approved pushes and
  every folder at once;
- one server per agent: many long-lived processes and ports, and T3 Code
  shows one server.

The spike (task 1) has to confirm three things: the hook's mutation of
`args.command` is honoured, the output and exit code pass through, and
the original text is what the operator sees on the card.

### D2. Plan inputs come from the session record
The agent, its folder and its grants are read from `spawned.json`, or from
the dev task record for a dev task, keyed by session id. A session with no
record (one the operator opened in T3 Code directly) gets the plan for its
folder's agent if the folder is an agent home, and otherwise the narrowest
plan: its folder only.

### D3. Approved commands run with credentials
When the gate's approval marker matches the command, the plugin builds
the plan with the credential hides lifted for that run only (`~/.ssh`, git
credentials, the GitHub CLI login). The approval is already bound to the
exact text and is one-use, so nothing widens.

### D4. Interactive commands
Long-running or TTY commands (dev servers, `--watch`) run in the sandbox
too. `--die-with-parent` ties them to the shell tool's process, as today.

## Risks / Trade-offs

- [Per-command bwrap start cost, about 10 to 30 ms] → acceptable next to
  model latency; measure in the spike.
- [Plugin API changes in OpenCode upgrades] → the canary runs a scripted
  push through a server session, and the doctor reports a sandbox that
  doesn't hold.
- [The operator's own sessions get the sandbox too] → their pushes go
  through cards anyway. An explicit per-agent opt-out in the roster is
  possible, but it isn't proposed.
