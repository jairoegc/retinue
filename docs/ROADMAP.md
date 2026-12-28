# Roadmap

Direction and pending work of the engine and its gate. The detail of each step
is its OpenSpec change: `openspec/changes/` here, and in `retinue-gate` for
gate work. What belongs to one instance (its roster, settings and rollout)
stays with that instance, not here.

A change that is only outlined gets its detail when it is reached. Explore
first; propose when the operator asks for a proposal.

## Current: adopt existing tools

Less code of our own: OpenCode is the only harness, T3 Code the panel and only
server, Engram the memory, and unused pieces go. One flow links work items,
branches, changes and docs. Each step ships alone, and nothing is removed until
its replacement works.

| Step | Change | Needs | Move on when | State |
|---|---|---|---|---|
| 1 | EST-29 `opencode-2-6` | | canaries and a real turn per Claude account | done, archived |
| 2a | EST-30 `work-item-flow` | | one real item through every stage | built; 4.1 to 4.4 open |
| 2b | EST-11 `session-org-sandbox` | 1 | a week without a false refusal | on for the first org since 2026-12-28; 3.4 open |
| 3 | EST-6 `t3-only-server` | 1, 2b | a week with our server stopped | 2.1 built; spike 1.1 and 1.3 next |
| 4 | EST-31 `native-cards` (gate) | 2b, 3 | fewer cards, none passing without one | outlined |
| 5 | EST-32 `retire-orchestrator` | 3, 4 | two idle weeks, nothing missed | outlined |
| 6 | EST-33 `auto-memory` | 3 | a month, then `learn` goes | outlined |
| 7 | EST-34 `retire-unused` | 5 | the operator picks what to remove | outlined |
| 8 | EST-35 `cross-org-messages` | 4, 5 | live question and answer across orgs | outlined |
| 9 | EST-12 `product-boundaries` | 5 | | draft, no specs |

2a and 2b run in parallel; step 6 needs only step 3.

OpenCode 2.6.7 notes for later steps: its automations stay off (their shell is
outside the gate); EST-32 and EST-35 decide on the native session create and
prompt tools; EST-31 gets per-call ids in Code Mode.

## Known gate weaknesses

- **Indirection.** Shell guards read literal text, so `bash -c`, `eval`, a
  program named by a variable and pipes into `sh` pass. Cheapest step: read a
  literal `sh -c` or `bash -c` again, and ask on `eval` or a variable program
  next to an external-write word.
- **The secrets guard matches command text**, so globs, a recursive search and
  a folder search get past it (measured on gate 0.3.5). The session box hides
  by file access instead. Its gap: a secret file created in a repo after a
  box starts stays readable to that box.

## Found, not filed

- `learn.py commit` only appends to `LEARNED.md`; it needs a card target and a
  size budget check.
- A failed final delegation hides the provider's error text.
- The mailbox has no task listing.
- The provider walk ignores which org the handled content belongs to; it
  should use the providers both orgs allow, and refuse when there are none.
- The state-owner guard asks to "declare an owner" for engine files; it should
  say they are the engine's.
- A session opened through T3 was not found by the server and had no mailbox
  (look at it in EST-6).
- From a boxed session, engine commands that load the whole instance fail on
  agents of hidden orgs.
- In a boxed session `test_no_leak.py` skips the deny-list checks, because the
  list is hidden: run it unboxed before publishing.

## Parked

EST-7 app deep link, EST-8 provider key broker, EST-9 model discovery, EST-10
network egress, the gate outside retinue folders.

Only when the operator asks: public release details, lifecycle bootstrap,
per-org platforms, the gate acting on an org's IP class, plugin and uv
packaging, renaming the instance.

## Ideas

Continuous deployment for the operator's own repos; Codex and Copilot
adapters; mixed pulse sources; a phone path; dev tasks on the harness; skills
linking; a done table generated from the archive; a task board; a doctor check
for drift (`dev` ahead of `prod`, unmerged `learn-*` branches); a standard
local tier.

## Open questions

- Do the terms of Copilot and Codex logins allow a third-party harness?
- Keep the one-time pairing link that skips the server password?

## Working notes

- A gate commit, specs included, means: patch bump, tag, `bin/gate_pin.py
  set`, commit `gate.pin.json`.
- A change to the roster, instance settings, grants or an `agent.json` makes
  the gate's policy stale: regenerate it in the same command.
- Plugin tests need bun on `PATH` (`~/.bun/bin`).
- Goldens run from the dev checkout with `PYTHONDONTWRITEBYTECODE=1`; they
  render the live cast, so read a failure against the cast's text.
- Use neutral keys in tests (`ACME-1`).
- A session box writes only in its own repo: engine and gate work each need a
  session in their own folder.
- Before archiving a change, tick its last tasks in a separate step. Removing a
  capability's last requirement needs `retire_capabilities: true`; a new
  capability gets a placeholder Purpose to replace.
- In a new repo, set the git identity and check commit authors and taggers
  before the first push.

Trackers: one Linear project per product; GitHub issues are a mirror.
