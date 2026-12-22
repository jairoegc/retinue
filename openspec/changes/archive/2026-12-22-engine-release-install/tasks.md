# Tasks

## 1. Probe (scratch only, no live state)

- [x] 1.1 Copy the engine with `git archive HEAD` into `/tmp/ri/opt/engine/0.0.0-probe`
  and point a scratch copy of the instance at it. **Done 2026-12-17**, with
  partial pass. Probe scripts: `/tmp/ri-probe/run.sh` and `scan.py`.
  - **Setup.** Everything derives from `$HOME` (`product.py`: pointer, state,
    data). The run used bwrap: root read-only, real `~/repo` read-only,
    scratch config, state and data laid over the live ones, no network.
    Every file access was traced with strace.
  - **Commands.** `instance.py check`, `doctor --area` for instance,
    manifests, instructions, gate, harness, schedule, state, skills, cast
    and specs, plus `delegate`/`schedule` usage.
  - **Clean.** The engine code itself never touches the checkout. The
    instance resolves through `bin` → the installed copy. Nothing wrote to
    any live path.
  - **Reads the checkout, by configuration (expected):**
    - agents' `CLAUDE.md` `@` imports;
    - the 9 skill links;
    - `instance.json` `cast`.
  - **Finding F1 (must fix).** `gate_pin.gate_dir()` takes the gate from
    the folder beside the engine (`engine_dir.parent / "retinue-gate"`), or
    from `RETINUE_GATE_DIR`. Without either, `live_gate_dir()` silently runs
    the engine's own older `gate/` copy, and the doctor marks it only amber.
    Under `<opt>/engine/<version>/` that sibling is missing, so an install
    would run the stale gate. The fix: the gate path comes from
    `release.json` (`<opt>/gate/current`), and the fallback is red, or is
    removed.
  - **Finding F2.** The live gate policy (`~/.config/retinue-gate/gate.json`)
    stores hashes of the instance's files by absolute path. The instance
    does not move in this change, so this is fine, but a scratch canary
    needs a scratch gate config (and so does task 1.2).
  - **Not done:** a delegation with a fake model. The engine has no fake
    model path for `delegate.py`, so it goes to 3.1's engine canary, which
    needs one.
- [x] 1.2 Same for the gate: run its canary from a copied tree. **Done
  2026-12-17** (`/tmp/ri-probe/gate.sh`): `v0.3.4` archived read-only, run
  under the copied engine with a scratch gate config, in bwrap without
  network.
  - Gated canary: live ("push was denied by the external-writes guard").
    Ungated control: not live (the push ran), as it should.
  - The gate's own pytest from the copy: 11 passed. No checkout reads.
  - **Finding F3 (fixed, unmerged).** `gate_pin.compare()` used git on the
    gate folder, so an install showed "gate checkout at unknown" and "the
    pinned commit is not in the checkout". Fix: with no `.git`, read
    `VERSION` and compare files by bytes; an installed engine lists its
    own files the same way.
  - **F1's doctor half (fixed, unmerged).** `gate_pin.runs_bundled()`;
    `check_gate_pin` is red when the engine's bundled `gate/` runs.
  - Both are commit `0f20a90` on branch `fix/gate-install-checks`
    (worktree `/tmp/ri-wt`), with tests. Suite: 2507 passed. The two
    tests that also fail on `dev` were left out: `test_golden`, and
    `test_no_leak` on company identifiers in specs. The live setup still
    reads green.
- [x] 1.3 List every place a product path is generated: units, skill
  links, `@` imports, OpenCode plugin entries. Compare it with the
  doctor's view. **Done 2026-12-17** (read only).

  | Where | Count | Written by | Doctor checks the path? |
  |---|---|---|---|
  | unit `ExecStart` (opencode, health, spend) | 3 | `oc_service.py` from `Path(__file__).resolve()` | no: only the opencode binary |
  | unit `ExecStart` pets pulse | 1 | pets installer | no |
  | `retinue-job@.service` | 1 | `schedule.py`, via `orchestrator/bin` | indirectly (bin link) |
  | instance `bin` link | 1 | by hand | yes: must resolve to the engine's `bin` |
  | skill links `learn` | 9 (one in a work repo) | `link_skills.py`, resolved | partly: a known root, not which engine |
  | `@` imports (`~/repo/agents/retinue/...`) | 4: orchestrator, doctor, finance, planner@jairoegc | by hand | exists, not which engine |
  | `instance.json` `cast`, `publish.allowed` | 5 | by hand | cast: yes |
  | OpenCode `plugins` | per start | `oc_serve.py` / `headless_opencode.py` from `live_gate_dir()` | gate area (now red on the bundled fallback) |
  | AGENTS.md mirrors | per org | `oc_org_config.py` (flattens imports) | instructions area: staleness |

  The account folders' `opencode.json` files also name product paths, but
  the gate blocks reading them. They are written at server start (the
  plugin list), so a restart regenerates them. Assumed, not read.

  - **Finding F4.** Generated paths come from `Path(__file__).resolve()`,
    which follows `current` to `<version>`. So units and skill links name
    the version, not `current`, which breaks D2 as written. Either:
    (a) adoption re-renders units and re-links skills (it restarts the
    units anyway), and D2 holds only for paths written by hand; or
    (b) the engine stops resolving its own path. Proposed: (a). It is
    simpler, and a unit then says exactly which version it runs.
  - **Doctor gap (goes to 5.1).** Nothing checks that unit `ExecStart`s,
    `@` imports and skill links point at the *same* engine as the one
    running the doctor.

## 2. Install and pin

- [x] 2.1 `bin/install.py <product> <tag> [--source DIR] [--opt DIR]
  [--sync]`: `git archive` into a `.partial` folder, then `INSTALL.json`,
  then a rename, then read-only. It refuses a non-`v<semver>` ref, a
  missing tag or an existing version. It never adopts.
- [x] 2.2 The `release.json` schema and loader, in `bin/release.py`
  (stdlib-only, so `gate_pin` can use it without importing the instance).
  `gate.pin.json` stays (D3 amended).
- [x] 2.3 `gate_pin.gate_dir()`: env, then `release.json`, then sibling.
  - 2.1–2.3: `99ed088`, merged into `dev`. Tests: `test_install.py`,
    `test_release.py`, gate_dir order. Scratch run: the real gate `v0.3.4`
    installed to `/tmp/ri-opt2`, read-only. A second install was refused.
    The engine resolved it through a scratch `release.json`, at the pin
    and equal.
- [x] 2.4 Doctor (instance area): a malformed `release.json` is red;
  `current` not at the adopted version is red; a `dev` checkout is amber;
  otherwise green per product.
- [x] 2.5 Tag the engine, pets and cast. Today only the gate has tags; the
  engine's `pyproject` says 0.1.0. Tag after tasks 4.x, so the first
  engine release already renders paths through `current`.
  - Local annotated tags, not pushed: engine `v0.1.0` (5bf242b, pyproject
    0.1.0), pets `v0.2.0` (e4c0d93, Cargo.toml 0.2.0), cast `v0.1.0`
    (6761def; the cast has no version file).
  - All four products (with gate `v0.3.4`) install read-only into a
    scratch opt. The engine canary passes on the installed `v0.1.0` with
    the real gate.
  - ~~Gap: no `install.py prune --keep 3`~~ Done (branch
    `fix/canary-deny`): newest N by version, never `current`'s target nor
    an unmarked folder, `--dry-run`, `--product`. 5 tests; a dry run on the
    live opt keeps everything at 3. Spec: "Old versions are pruned on
    request". The four over-long requirements are split (`openspec
    validate --strict` clean).

## 3. Adopt

- [x] 3.1 `bin/adopt.py <product> <version>`: install if missing, check
  the pair (the engine's `gate.pin.json` against the gate's `VERSION`, both
  ways), run the canary (D4), flip `current`, record. Units restart only
  with `--restart`; the server only with `--restart-server`, because it
  ends live sessions. Otherwise it prints the restart to run.
  - A pin bump deadlocked: the new gate is refused against the running
    engine's pin and the new engine against the running gate.
    `adopt.py engine <v> --with-gate <v>` adopts both as one step (gate
    canary, engine canary against the new gate, both flips, one record);
    6 tests in `tests/test_adopt.py`.
  - Canaries, tested against the real products (read only):
    - gate: the OpenCode canary on the scratch `v0.3.4` install, live;
    - cast: 19 cards parse;
    - pets: the pulse loads (it has no run-once mode);
    - engine: `instance.py check` plus `doctor --area instance` from a
      copy of `dev`, against a scratch copy of the instance under bwrap
      (scratch config, state and data, no network, `~/.secrets` hidden).
      A deliberately broken copy fails it.
- [x] 3.2 `--previous` flips back (its canary runs again) and keeps
  history: the version rolled back from goes in, the one rolled back to
  comes out.
- [x] 3.3 `--dev <dir>` / `--no-dev` per product; the doctor shows amber
  (2.4).
  - 2.4 and 3.1–3.3: commit `bdf9b56` on `feat/adopt` (worktree
    `/tmp/ri-wt4`). Suite: 2544 passed.

## 4. Point everything at installs

- [x] 4.1 Unit rendering (`oc_service.py`, `schedule.py`) uses
  `<opt>/<product>/current` and its environment's python.
  - `release.stable_dir()` / `instance.engine_dir(home)`: the adopted
    folder, unresolved, else the running engine (also when release.json is
    malformed or `current` is broken). The OpenCode, health and spend units
    use it. `schedule.py`'s job unit already goes through the instance
    `bin` link. The python stays `sys.executable` (D5 deferred: stdlib only).
  - Also found: the gate policy's mailbox script path (the gate resolves it
    per check, so `current` survives an adoption without regenerating) and
    the bin-link fix hints.
  - Not the engine's: the pets pulse unit (`pulse.py install`), the `@`
    imports and instance.json's `cast`. They are instance or pets files,
    switched in dev-use-split step 1.
- [x] 4.2 `link_skills.py` links into `current`: links are written
  unresolved and compared by their own text, so a link to a checkout or a
  version folder is re-pointed. The skill roots keep the running engine's,
  so links made before adoption stay ours. No live link changes until the
  engine is adopted (checked: every retinue-made link is absolute and
  already unresolved).
- [x] 4.3 OpenCode plugin paths (`opencode_gate.py`) resolve through
  `current`. The gate's plugin folder comes from `gate_dir()` (release-aware,
  `99ed088`). Retinue's own plugin is the running engine's, written per
  server start, so it matches the code that runs (D7).
  - 4.1–4.3: commit `6a13ce4` on `feat/stable-paths` (worktree
    `/tmp/ri-wt5`). Tests: `test_stable_paths.py`. Suite: 2553 passed.
- [x] 4.4 (F1) Resolve the gate from `release.json`
  (`<opt>/gate/current`), not from the engine's sibling folder. ~~Make the
  fallback to the engine's bundled `gate/` red in the doctor~~ (done,
  `0f20a90`), then remove that copy once one release has run from the
  install.
  - Done `4af4c11` (branch `fix/canary-deny`): `gate/` removed;
    `gate_pin.require_gate()` / `GateMissing` (doctor red), `gate_pin.py
    dir`; drift code gone. `gate_policy`'s policy and `opencode_gate`'s
    canary stub load lazily, so the ledger and oc_auth start with no gate.
    Tests run against the real gate (conftest: `$RETINUE_GATE_DIR`, else
    `gate_pin.gate_dir()`); `cover`/`unknown_tools` bun tests moved to
    `opencode/` via `live_gate.ts`. pytest 2571 passed, bun 145; canary
    passed from a copy with no `gate/` against live gate 0.3.4.
  - Follow-up (product-boundaries): the gate's own guard tests
    (`tests/gate/`, 20 files) still live only in the engine and now run
    against the gate the engine finds. They belong in retinue-gate.
- [x] 4.5 Give `delegate.py` a fake model for canaries (no provider,
  canned events), so the engine canary can run one delegation end to end.
  - Done without touching `delegate.py`: `bin/delegate_canary.py` points
    the `local` provider at the gate's canary stub inside the box and holds
    the doctor agent to it. The stub asks for a push (the gate denies it),
    then answers. The engine canary is now: instance check, the new
    engine's gate policy write, doctor, one delegation.
  - Findings: (a) the scratch can't be in `/tmp`, because each headless run
    mounts an empty `/tmp`; it lives in `~/.cache/<product>/canary`.
    (b) The box needs its own gate policy, rewritten after the roster
    change, because the policy hashes the roster. (c) An installed engine
    finds no gate beside itself, so the gate must be adopted first (or
    together); the canary passes the gate that runs now.
    (d) D4's `schedule.py rerender --dry-run` doesn't exist; left out.
  - Tested by hand with the real products (engine copy, real gate, scratch
    instance): passes. A copy with a broken `delegate.py` fails at the
    delegation step. Commit `fd287db`.

## 5. Doctor and specs

- [x] 5.1 Doctor check: red when a unit, import, skill link or plugin
  path points into a source checkout and no `dev` is set; amber when `dev`
  is set.
  - Instance area, per adopted product: its units, the instance `bin`
    link, agents' skill links and `@` imports, instance.json `cast`, the
    gate in use and the doctor's own engine. With `dev` set, the amber row
    from 2.4 already covers it. Commit `5bf242b`.
  - Dry run against the live setup (read only) lists exactly the
    dev-use-split inventory: engine 18 (3 units, the bin link, 9 `learn`
    links, 4 `@` imports, the doctor itself), gate 1, pets 1 (pulse
    unit), cast 1. That is the switch's checklist.
  - 4.5 and 5.1: branch `feat/canary-doctor` (worktree `/tmp/ri-wt6`).
    Suite: 2564 passed.
- [x] 5.2 Spec deltas: `engine-instance` (release.json, install paths),
  `doctor` (the new check), `engine-skills` (links into installs).
  - Written as ADDED requirements under `specs/` (drafts, uncommitted).
- [x] 5.3 Tests: install, adopt and rollback in a temp opt folder, with
  fake canaries (`test_install.py`, `test_adopt.py`, `test_release.py`).
