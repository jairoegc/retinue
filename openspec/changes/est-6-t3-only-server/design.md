# Design

## Context

Known from the spike (T3 0.1.13, OpenCode 2.2.7): T3 stops an unused
OpenCode somewhere between 90 seconds and 7 minutes after the last turn.
`t3 thread send` starts it again and the agent remembers the conversation.
`t3 thread start` prints a log line before the id, so scripts take the last
line. Not tested: our own mail code driving the wake, and T3 launching the
boxed binary.

## Decisions

### D1. The wrapper is the only entry point
T3's provider points at one executable installed with the engine. It resolves
the pinned OpenCode, sets the config and environment `oc_serve.py` builds
today, starts the outer box and execs the binary. It refuses to start when
the pinned version or the plugin is missing, so an update from T3's button
cannot swap the binary unnoticed.

### D2. The plugin is the source of session facts
`est-11-session-org-sandbox` already has the plugin record id, folder, agent
and org. This change adds the title and the T3 thread. Everything that asked
the server's API reads those records.

Matching a thread to its session is the weak point: today the engine finds a
new session by title and folder through the API. Task 1.2 checks what T3
exposes. If it exposes nothing, the first message carries a one-time mark
that the plugin reads and removes.

### D3. A host service delivers mail
Today the delivery tick runs inside the plugin, so it stops with OpenCode. A
user timer runs it on the host instead, and a path unit triggers it as soon
as a message is stored. It wakes through `t3 thread send` and opens through
`t3 thread start`. The T3 login stays out of every box that way.

"Busy" and "idle" come from the plugin's records. An OpenCode that is off
counts as idle.

### D4. No fallback
One path is the point of the change. If T3 is down, the message stays unread
and the next tick tries again. No notice: a stopped front-end is evident on
its own (operator, 2026-12-29).

### D6. One switch until the old path went
`opencode.managed_by: "front-end"` in the instance moved every caller. 4.1 set
it; 4.3 removed it with the old path, and an instance that still carries the key
loads and ignores it. Not checked by the doctor: which binary the front-end's
provider names, since its data is not read.

### D5. Order of the switch
Add the new path, move callers one module at a time, keep our unit stopped but
installed until 4.2 passes, then delete it. Going back is starting the
unit and restoring T3's server address.

## Risks

- [T3 becomes a single point of failure] → its service restarts by itself,
  the doctor checks it, and headless routines do not depend on it.
- [T3 changes its CLI output] → T3 is pinned; the canary covers start, send
  and close.
- [Turns sent through T3 run with Full access] → the gate's card and the
  boxes do not depend on T3's mode; task 1.3 proves it again under T3.

## OpenCode 2.6.7 (measured in EST-29)

- The embedded web UI needs a recent browser (Chrome or Edge 137, Firefox
  153, Safari or iOS 27) and new pairing; session cookies are gone.
- T3 starts OpenCode with its own config: check that `automations` is off
  there too.

## Spike 1.1 and 1.3: procedure (the operator runs it)

A scratch front-end with its own base folder and port, kept apart from the
daily one: its built-in OpenCode provider gets the installed
`bin/front_opencode.py` as binary path and no server URL. A second OpenCode
provider does not work, and neither does a PATH shim. The scratch one imports
existing thread history, so delete its base folder afterwards.

1.2 will not read the front-end's data: sessions are not allowed to. The
first message carries a one-time mark that the plugin records.

### Spike 1.2 and 1.4: `rehearsal.py`

Same scratch front-end, but its provider binary is the development checkout's
`bin/front_opencode.py`, which has the plugin's session records. With it
running, the operator runs `python3 rehearsal.py` from this folder.

Results, 2026-12-30 (development checkout, outer box on):

- 1.2: the mark in the first message tied the thread to its session.
- 1.4: the front-end stopped the idle OpenCode; a transient host service with
  the delivery units' `PATH` sent a turn, a new OpenCode answered, and the
  agent kept its context.

### Results, 2026-12-28 (engine 0.1.8, OpenCode 2.6.7, outer box on)

- 1.1: the front-end started the wrapper and a thread in each of two orgs
  answered, each on its own org's Claude login.
- 1.3: with Full access the gate's card appeared; it offered approve, decline
  and cancel, nothing that widens to the workspace. A decline stopped the call.
- 1.4, half: the front-end stopped the idle OpenCode, and a message typed
  later found the context. A wake from a host timer is not tried yet.
