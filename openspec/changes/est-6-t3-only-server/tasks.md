# Tasks

## 1. Spike (scratch T3; the operator runs the `t3` commands)

- [x] 1.1 T3 launches the wrapper with the outer box; a real reply on both Claude accounts
- [x] 1.2 How a T3 thread is matched to its OpenCode session without the server API
- [x] 1.3 The gate's card still appears in Full access, and "allow for workspace" does not widen it
- [x] 1.4 A host timer wakes a stopped OpenCode and the agent keeps its context
- [x] 1.5 Record the results; stop if 1.1 or 1.3 fails

## 2. New path (tests first)

- [x] 2.1 The wrapper: pin, config, environment, box, refusals
- [x] 2.2 Plugin: title, thread and busy state in the session record
- [x] 2.3 Host delivery: timer and path unit
      (built, not installed. Left for 4.1: turn the plugin's own delivery off.
      A notice when the front-end is down was dropped: it would be evident)
- [x] 2.4 `front_end.py`: open, send and close without the server

## 3. Move the callers

- [x] 3.1 `spawn`, `devtask`, `notify`
- [x] 3.2 `session_spend`, `opencode_sessions`, `agent_match`, `annotate`
- [x] 3.3 Doctor: `instance`, `mailbox`, `opencode`, `phone`
- [x] 3.4 `brief`: only if EST-34 has not removed it by then

## 4. Switch

- [x] 4.1 Operator sets the provider in T3; our unit stopped but installed
- [x] 4.2 Real use, once each: summon, mail, dev task, approved push, phone
      (all pass on 0.1.10, 2026-12-30)
- [x] 4.3 Remove the unit, the health timer, the password and the dead code
      (the operator runs `bash cleanup.sh` once, from this folder, to remove
      the installed units and the password file)
