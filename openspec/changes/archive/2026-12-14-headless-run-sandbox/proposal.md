# Proposal

## Why

The gate's shell guard and OpenCode's native permission rules both judge a
command by its text. The gate spike (orchestrator
`docs/native-permissions-decision.md`, 2026-12-04 to 12-08) measured it:

- native `deny "git push *"` let 9 of 11 rewritten pushes through
  (`eval`, `bash -c`, `$(echo git)`, base64 into `sh`, `${IFS}`, a Python
  subprocess, `/usr/bin/git`, `env git`);
- the live gate let 7 of 11 through;
- a malformed rules file fails open;
- the same run inside `bwrap` with a read-only root landed **0** pushes,
  and OpenCode ran normally in it.

Delegated and scheduled runs are where nobody watches the session, so they
are where a text guard alone is weakest. bubblewrap is already installed on
the host.

## What Changes

- Headless OpenCode runs (`run_opencode`: delegations, scheduled checks and
  routines) start inside a bubblewrap sandbox:
  - the root file system is read-only;
  - writable: the run's working folder, the folders the run is granted
    (`add_dirs`), the run's account directory, the engine state folder (the
    gate and the mailbox write there), and a private `/tmp`;
  - hidden (an empty tmpfs or a missing file over them): the secrets store,
    `~/.ssh`, `~/.git-credentials`, `~/.config/gh`, the front-end credential
    stores the gate already lists, and other accounts' directories;
  - a private PID namespace, killed with the parent.
- The network stays open, because the model provider is reached over
  HTTPS. Pushes and API writes are stopped by the missing credentials, not
  by the network. Closing the network behind a proxy is left for later.
- The run fails closed: when the sandbox cannot start (no `bwrap`, a user
  namespace refused), the run returns `sandbox-unavailable` and the model
  is never called, the same way `gate-not-live` works. An instance switch
  `services.sandbox.headless` (default on once shipped) and a doctor check
  report it.
- The gate keeps running inside the sandbox unchanged: it becomes the
  second layer, still drafting external writes and judging MCP calls.

Out of scope: interactive server sessions (the OpenCode server and the
sessions T3 Code shows), MCP writes (they go through the MCP server's own
credentials, outside the shell), and provider keys in the account's login
store, which the run must read to call the model.

## Impact

- `bin/headless_opencode.py` (argv wrapping in `_run`), `bin/run_env.py`
  or a new `bin/sandbox.py` (mount list builder), `bin/doctor.py`,
  `instance.example`, the `agent-runs` spec.
- A run that today writes outside its granted folders through the shell
  (not through the write tools) will fail; that is the intended change, but
  dev tasks and routines need a check before the switch defaults on.
- Gate canary: must run inside the same sandbox, so "gate live" is proven
  for the process that actually runs.
