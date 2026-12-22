# Proposal (draft, from explore 2026-12-09)

> **Resumed (2026-12-22).** The pause ended: the instance runs the engine
> from installs (`engine-release-install`, archived 2026-12-22) and the
> product repos live in `~/repo/jairoegc/` (`dev-use-split`, archived
> 2026-12-22). Tracked as Linear EST-6 (project retinue). The operator is
> gathering more input to re-explore and re-propose; until then this stays a
> draft, with no `tasks.md` or `design.md`. `product-boundaries` follows.

## Updates since the explore (2026-12-22)

- **The gate is its own product, and optional.** The engine no longer
  carries a `gate/` copy (engine-release-install 4.4) and, per the operator
  (product-boundaries, 2026-12-22), ships without it: the gate is a
  recommended add-on. So `runtime.check_harness` must refuse only what needs
  a gate, not every ungated run. "The gate keeps two front doors" below
  describes the gate product; the engine finds it through `release.json`.
- **Where things live now.** Engine, gate, pets and casts are in
  `~/repo/jairoegc/`, installed under `~/.local/opt/retinue/<product>/current`.
  Paths in this draft that say `retinue/...` or `retinue-gate/...` are the
  products' own repos.
- **O7 still depends on `feature-review`**, a draft in the instance repo
  (`agents/orchestrator`), not yet committed.
- **Not yet run:** spikes O1–O7 and G1–G2, and the four open questions.

## Why

T3 Code is the operator's front-end, and it is not a harness: it drives
harnesses (Claude Code, Codex, OpenCode, Pi, any ACP agent) and shows their
threads and approval cards (T3 docs, read). Today OpenCode is the only
harness retinue supports. Its coupling is spread over about 30 engine files
and two plugins:

- headless runs: `bin/headless_opencode.py`, `delegate.py`, `schedule.py`;
- permission rules: `bin/oc_permissions.py`;
- per-run config and accounts: `oc_org_config.py`, `oc_auth.py`,
  `opencode_providers.py`, `run_env.py`;
- server and sessions: `oc_serve.py`, `oc_service.py`,
  `opencode_sessions.py`, `spawn.py`;
- plugins: `retinue/opencode/*.ts`, `retinue-gate/gate/opencode/*.ts`;
- `runtime.check_harness`, which refuses any harness but `opencode`.

The operator wants to keep the freedom to run Claude (two subscriptions),
Copilot, DeepSeek, a local model and, later, Codex, and to change harness
without a rewrite. The explore (scout run `20261208-232424`, the gate spike
in orchestrator `docs/native-permissions-decision.md`) found:

- No single harness covers all of these better than OpenCode does now.
  - Codex has no Claude-subscription or DeepSeek path (read).
  - The Claude Agent SDK is Claude-only, and third parties may not offer
    subscription login (read).
  - Pi has no permission system (read).
- T3 can be the multi-provider layer itself. Through it:
  - Claude Code instances, one per `CLAUDE_CONFIG_DIR`, serve the Claude
    subscriptions.
  - Codex runs natively.
  - Copilot runs as `copilot --acp`.
  - OpenCode serves DeepSeek, the local model and the free models.
  - `delegate_task` crosses providers.

  All read, none tested.
- Each of those harnesses would need the gate, and most speak one hook
  format: Claude Code, Codex, Copilot CLI, Crush, OpenHands and Cline all
  document a Claude-compatible `PreToolUse` veto hook (read). The gate's
  Python guards still emit that format (`retinue-gate/gate/common.py`).
  Retiring the "Claude hook path" (native-permissions follow-up 3.2c) would
  delete the adapter a second harness needs.
- The boundary is the OS sandbox, not a harness feature: bwrap around
  OpenCode stopped every push evasion (tested). Codex and Copilot ship their
  own bwrap sandboxes. Claude Code sandboxes shell only (read).

## What Changes

- A harness interface in the engine (`bin/harness/`). Each adapter has the
  same parts: build argv, sandbox wrap, parse events into `RunResult`, turn
  roster tools into rules, find live sessions. `opencode` becomes the first
  adapter. Behaviour does not change.
- `runtime.check_harness` accepts any harness that has an adapter and a
  proven-live gate, instead of the literal `opencode`.
- The gate keeps two front doors over the same Python guards:
  - the OpenCode plugin;
  - a Claude-format command hook, renamed "hook path" rather than "Claude
    path".

  Follow-up 3.2c changes from "drop the Claude hook path" to "keep it,
  harness-neutral". **Decided by the operator 2026-12-14.**
- Provider routing (`provider_policy.py`, `model_tiers.py`) names a
  provider and a harness. The `subscription → claude-agent` mapping becomes
  one row of a table, not a constant.
- The headless sandbox (`headless-run-sandbox`, shipped 2026-12-14) moves
  behind the adapter, so every harness gets it.

## Who runs the OpenCode server (decision: keep ours, as T3's external server)

Headless runs already use no server (`opencode run --standalone`). T3 Code
always drives OpenCode through a server (its OpenCode SDK), either one it
manages or an external one at a URL (T3 docs, read). So "no server" is not
possible for interactive sessions. The real choice is who owns the server:

| | retinue's server (today) | T3-managed server |
|---|---|---|
| Version pin, "adopted only after proven live" | kept (`gate.pin.json`, `oc_service.py`) | T3's update button upgrades the CLI; the pin is lost unless the binary is a wrapper |
| Account dir, XDG, env fence, plugin config | ours (`oc_serve.py`) | only through a Binary-path wrapper (assumed possible) |
| Engine calls to the server API (spawn lookup, close, doctor, pending cards) | known address and password | T3 picks them; the engine can't reach them |
| Fallback when T3 is down | direct sessions still open | none |
| Code we drop | none | `oc_service.py`, most of `oc_serve.py` (about 950 lines) |

Keep ours. Revisit only if the engine stops calling the server API: when
spawn, close, wake and the pending-card view all go through T3 (thread CLI,
MCP events).

Not in this change:

- adding Codex, Claude Code or Copilot-ACP as a second adapter (a follow-up,
  once T3 card behaviour for it is tested);
- replacing `retinue_spawn`, the mailbox or scheduling with T3's
  `delegate_task`, thread MCP or workflows (needs its own explore: those T3
  features have no data-class routing, gate or budgets);
- dropping the OpenCode server.

## Front-end: Orca (spikes, operator 2026-12-14)

Decision: option A. Retinue stays whole and the front-end may change, today T3 Code,
possibly Orca. `front_end.py` is the only seam, so Orca would be a second
front-end there (opens a worktree and an OpenCode terminal through the
`orca` CLI), not a replacement for the engine. The operator also wants to
know whether more can move to Orca later; these spikes answer that. All run
in scratch dirs with their own XDG dirs; none touches the live server.

What is known (Orca docs, read 2026-12-14):

- Orca runs any terminal agent, one worktree per task. Structured chat
  exists for OpenCode 2.x, Copilot (CLI ≥ 1.0.88), DeepSeek Harness and
  others, but **WSL and SSH sessions are terminal-backed only**. The
  operator is on WSL2.
- Orchestration (runs, tasks, workers, messages, decision gates) is
  experimental and behind a setting. Its panel is unavailable, and the
  legacy commands are already retired.
- `orca automations` (cron, RRULE) run only while the Orca runtime is up.
  They are not sandboxed by retinue.
- Bots reach Slack, Linear and GitHub through Orca Cloud, which keeps text
  up to 7 days.
- `orca artifacts share` publishes public links, on by default. It is a new
  outbound path.
- Orca installs its own agent status hooks into agent configs
  (`~/.codex` documented).

Spikes:

- **O1 Gate under Orca.** Launch OpenCode from Orca (terminal, and
  structured chat where it exists) through a wrapper that sets retinue's
  config dirs. Pass: the gate denies a `git push` and a secret read, and a
  forceAsk raises a card. Also try it with the gate in the global config
  (see G1).
- **O2 Cards and phone.** Where does a gate card show under Orca: the
  OpenCode TUI, Orca's chat, or Orca Mobile's "needs input" ping? Can the
  operator answer it from the phone?
- **O3 WSL2 shape.** Compare Windows Orca with a WSL host (terminal only)
  and Linux Orca under WSLg. Check which gives structured chat for OpenCode.
- **O4 Front-end seam.** Can `front_end.py` open a session in Orca from a
  script (`orca worktree create`, `orca terminal create --command`) and
  find it again for close and notify links? Does Orca have a deep link?
- **O5 Orca's own hooks.** Do Orca's status hooks touch OpenCode's config
  or plugins? Do they coexist with the gate plugin?
- **O6 New outbound paths.** List the `orca` CLI commands that write
  outside the machine (artifacts share, bots, PR actions). The gate must
  block them in sessions, as it blocks `t3`.
- **O7 What could move later.** Compare Orca orchestration and
  automations with retinue delegation, the mailbox and schedules, against
  the roles review in change `feature-review` (in the instance repo). Desk study only, no
  migration.

## Gate everywhere (spike, operator 2026-12-14)

The operator expected the gate to run in every repo and every tool. It
does not (read, 2026-12-14):

- Claude Code: per repo only. It is in `.claude/settings*.json` of the
  agent repos and of some company repos. `~/.claude/settings.json` has no
  hooks, so other repos run ungated.
- OpenCode: only retinue's server and headless runs load the plugin.
  `~/.config/opencode` has no plugin entry, so a plain `opencode` (CLI,
  VS Code, Orca, T3-managed) runs ungated.
- Codex, Copilot CLI: no gate hook configured.

- **G1 Global install.** Install the gate at user level: the OpenCode
  global plugin, `~/.claude/settings.json` hooks, and Copilot and Codex
  hooks where they exist. Measure the cost for repos outside retinue,
  where the gate has no org policy to read: does it fail closed, slow
  every call, or need a default policy?
- **G2 Doctor check.** The doctor reports every agent CLI on the host whose
  config does not load the gate.

## Open questions (need a scratch test before design)

1. T3 makes new threads Full access by default. Does the gate plugin's
   `forceAsk` still raise a card on an OpenCode thread in Full access?
2. Does T3's "Allow for workspace" widen past the gate's never-widen rule?
3. A second harness in T3 (Claude Code, Codex): can the gate's hook run
   there without the operator trusting it by hand each time? Codex's
   `/hooks` trust, Claude's settings source.
4. Codex hooks do not support `ask` (read). How would a card reach T3?

## Impact

- `bin/headless_opencode.py` and `bin/oc_permissions.py` move under the
  adapter.
- `bin/runtime.py`, `bin/delegate.py`, `bin/schedule.py` and
  `bin/doctor_checks/harness.py` change.
- The specs `agent-runs` and `provider-routing`, and the gate's
  `safety-gate` wording on hooks, change.
- No change for the operator until a second adapter ships.
- Spikes O1–O7 and G1–G2 run before the design. Their results may add
  `bin/front_end.py` (an Orca front-end), a gate install script, and a
  doctor check for ungated agent CLIs.
- O7 depends on change `feature-review` (in the instance repo).
