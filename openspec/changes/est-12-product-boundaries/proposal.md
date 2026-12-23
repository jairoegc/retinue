# Proposal (draft, from explore 2026-12-14)

Tracker: EST-12. A draft with no specs yet, so `openspec validate` fails on
it. It follows EST-32, which retires the orchestrator: the contracts are
written for the products as they are after that.

## Why

retinue, retinue-gate, retinue-casts and retinue-pets are separate repos
with separate licences, but they do not behave as separate products yet:

- **Versions.** Only the gate is tagged (`v0.3.4`). The engine, casts and
  pets have no versions.
- **Contracts.** What each product promises the others lives in engine
  code: the gate's hook names in `runtime.GATE_HOOKS`, the persona hook
  rules, the pets pulse reading engine state.
- **Defects.** The doctor flags agents that name engine paths or the
  roster in their own files, against the standalone contract.
- **Agent workflow.** How agents build these products (who changes which
  repo, how a change that spans two repos lands, how use feeds back into
  development) is not written down.

The operator wants each one usable and developed on its own.

## What Changes

A description of the products, then the minimum to make it true. This
change builds on `engine-release-install` (archived 2026-12-22), which gives
the products a version and an install.

### 1. One page per product, with its contract

| Product | Stands alone as | Provides | Depends on |
|---|---|---|---|
| retinue-gate | an approval gate for any coding agent | hook interface (Claude-format `PreToolUse` command hook, OpenCode plugin), policy file schema, approval-card log, canary | nothing from the engine |
| retinue (engine) | agent team runtime | roster, delegation, mailbox, schedules, front-end seam, doctor | a gate version range, a harness (see `est-6-t3-only-server`) |
| retinue-casts | persona packs (data) | cast schema: roles, names, voice, look | the schema version only |
| retinue-pets | read-only desktop view | nothing | an engine state-read contract (versioned) |

Each contract becomes a versioned spec in its own repo. A consumer
declares the range it accepts, for example `gate >=0.3,<0.4`, and
`adopt.py` refuses a mismatch.

### 2. Dependency direction

- The gate never imports or names the engine.
- Casts are data with a schema.
- Pets read engine state only through one documented read API, not
  through file layouts.
- The engine is the only product that knows the others.

### 3. Agent workflow for building the products

- Each product repo is a developer agent in the development org. Changes
  go through dev tasks: a worktree, then review, then a tag.
- A change across products lands contract-first:
  1. the provider repo releases the new contract version;
  2. the consumer bumps its range;
  3. `adopt` proves both together.
- Use feeds back into development through one path: engine issues and
  learnings found in use are filed in the development org's tracker as
  drafts for the operator. Agents in use never edit product repos
  directly.
- The planner of the development org owns the product roadmap.

### 4. Release flow

```
tag → install → canary → adopt → (operator) push tag and release notes
```

Pushes stay external writes behind the gate.

## Decisions

1. **Pets is its own product.** It is compatible with retinue and with any
   agent, not an engine add-on.
2. **Roles are not a new pack.** Packs were dropped, so no new repo. The
   role texts (`roles/`) are persona material and travel with casts, unless
   they prove to be engine-only. Open: whether they help retinue without a
   cast at all.
3. **The engine ships without the gate.** The gate is a recommended add-on.
   `check_harness` must then refuse only what needs a gate, not every run
   (to be specified).
4. **Release version per instance.** `release.json` records which version of
   each product the instance uses. Kept: it is what `adopt`, the doctor and
   rollback read.

## Open questions

1. Versioning rule: semver per product, and what counts as breaking for a
   cast schema or a policy file? (Not decided.)

## Known issues (filed from the review, to keep in mind)

- 11 engine specs and the gate's `safety-gate` spec fail
  `openspec validate --strict`, before this round.
- `test_personal_task_stops_at_the_personal_threshold` fails: the run stops
  at "jairoegc may not use copilot" before the budget check.
- The doctor checks neither Claude Code settings nor swarm's import for code
  running from a checkout.
- The doctor reports "named card never does not exist", a likely false
  positive.

## Impact

- Docs and specs in all four repos.
- Fixes for the standalone-contract defects the doctor already reports.
- A versioned state-read API for the pets.
- Range checks in `adopt.py`.
