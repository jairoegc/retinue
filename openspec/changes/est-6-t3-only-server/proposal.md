# Proposal

Tracker: EST-6. Step 3 of the option A sequence; needs EST-29 and EST-11.
Reworked 2026-12-23 from `harness-seam`.

## Why

Retinue runs its own OpenCode server only so that T3 Code and the engine can
connect to it. That costs a service, a health timer, a password, a second web
UI and a fallback path, plus code in about a dozen modules that call its API.

T3 can manage OpenCode itself. The spike of 2026-12-23 showed that a message
wakes an agent while its OpenCode is off, that one provider serves both Claude
accounts through a wrapper that picks the login from the folder, and that the
native card works.

## What Changes

- **T3 starts OpenCode**, through a retinue wrapper set as the provider's
  binary. The wrapper sets the pinned version, the config that loads the
  plugins, the outer box and the account environment.
- **Opening, waking and closing sessions go only through T3.** A failure is
  reported; nothing opens elsewhere.
- **The plugin records each session** (id, folder, agent, thread), so the
  engine no longer asks the server's API.
- **One small host service delivers mail**, also while OpenCode is off.
- **Removed once the above works:** our server unit, its health timer and
  password, the OpenCode web UI, the direct fallback, `oc_service.py`, the
  server API canary, and the server parts of `oc_serve.py`.

## Dropped from the earlier draft

- A harness interface with several adapters: OpenCode is the only harness, so
  it would have one user.
- The Orca spikes: Orca was rejected on 2026-12-22.
- "Gate everywhere" (G1, G2): it belongs to `retinue-gate` and does not block
  this. It stays parked in the roadmap.

## Capabilities

### Modified Capabilities
- `front-end`: T3 manages the only server; no fallback.
- `agent-runs`: no session is opened on a server of our own.
- `agent-messaging`: mail is delivered while OpenCode is off.
- `doctor`: checks the T3-managed OpenCode instead of our unit.
- `engine-instance`, `opencode-version`, `dev-tasks`, `scheduled-checks`: no
  server unit, no server API canary, sessions are threads.

## Impact

- Callers of the server API: `agent_match`, `annotate`, `brief`, `devtask`,
  `doctor`, `front_end`, `notify`, `opencode_sessions`, `spawn`,
  `session_spend`, and four doctor checks.
- Operator, by hand: the provider settings in T3 and the `t3` commands, which
  the gate blocks in sessions.
- Lost: opening a session when T3 is down. Plan B while migrating is
  `opencode serve --service`.
- Headless delegations are unaffected; they use no server.
