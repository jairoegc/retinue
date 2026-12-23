# EST-29: OpenCode 2.6.7

## Why
The pin is 2.2.7 and 2.6.7 is current. The later steps of option A depend on
how OpenCode loads plugins, runs subagents and names tools, so they should be
built against the version that stays.

## What changes
- Pin 2.6.7, installed beside 2.2.7 (`~/.local/opt/opencode/<version>`).
- Every config the engine writes turns built-in automations off.
- A canary for the server's HTTP API (`bin/oc_api_canary.py`).

## Measured on 2026-12-23 (stub model, temporary HOME, both versions)

| Check | Result |
|---|---|
| gate denies a push; fails without the plugin | pass |
| queued prompt waits for the running turn | pass |
| sandboxed delegation from the live engine | pass |
| `run` waits for a background subagent; its push is denied | pass |
| `OPENCODE_SESSION_ID` in the shell | present in both |
| `"automations": false` accepted | pass |
| 2.2.7 opens a database migrated by 2.6.7 (59 to 80 migrations) | works for a plain turn |

Not measured: the server HTTP API (the gate refuses a session that sets a
server password), Code Mode under a real policy, a real model turn, and T3.

## Changes in OpenCode that matter here

| Change | Effect | Where it is handled |
|---|---|---|
| 2.3: subagents always run in the background | the parent answers twice; delegation keeps the last text | nothing to do |
| 2.4: automations; a shell action is approved once, then repeats | runs outside the tool hooks | turned off here |
| 2.4: `opencode.session_rename` is now `opencode.session.rename` | a rename asks for a card | gate, task 3.1 |
| 2.6: `session.create` and `session.prompt` on by default | a second way to reach another session; an approval card today | EST-32, EST-35 |
| 2.6: subagents nest two levels | deeper child sessions | EST-11 |
| 2.6: a foreground shell call moves to the background after at most 10 minutes | the sandbox must survive it | EST-11 |
| 2.5.1: plugins load in the background again | the first tool call may come before the gate | task 3.2 |
| 2.4: each Code Mode call has its own call id; hooks get `codemode` | finer cards | EST-31 |
| 2.6: web UI needs a new browser and a new pairing | devices must pair again | task 2.4 |
| 2.6: forward-only database migrations | back up before switching | task 2.1 |
| 2.4: Claude Agent `configDir` takes a list and rotates on limits | never list another org's account | note only |
