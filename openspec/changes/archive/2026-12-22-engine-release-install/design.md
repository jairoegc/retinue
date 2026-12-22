# Design

## Context

Read on 2026-12-14, before any test:

- Engine code finds its own folder from the script path
  (`ENGINE_DIR = Path(__file__).resolve().parent.parent` in `gate_pin.py`,
  `opencode_gate.py` and `migrate_gate_hooks.py`). No engine source file
  names the checkout path.
- The paths to the products come from outside the code:
  - the instance's `instance.json` names each product's folder (engine,
    gate, pets, cast);
  - generated systemd units (`oc_service.py`, `schedule.py`) bake in the
    engine path;
  - `link_skills.py` makes symlinks into the engine;
  - instruction files `@`-import role texts from the engine.

So the move should be a change of configuration, not of code. Task 1.1
tests that before anything else.

## Decisions

**D1 Install layout.**
`<opt>/<product>/<version>/` holds a copy of the tagged tree (`git
archive <tag>`, no `.git`), made read-only after install.
`<opt>/<product>/current` is a symlink to the adopted version, and
`<opt>` defaults to `~/.local/opt/retinue`. A copy is used instead of a
worktree so that nothing can edit a live version by accident.

**D2 Everything points at `current`.** The instance's product paths, the
unit `ExecStart`s, the skill links and the `@` imports all name
`<opt>/<product>/current/...`. Adopting a version moves one symlink and
restarts units, and the paths stay the same.

**D3 `release.json` in the instance.** Amended 2026-12-17 (built as
`bin/release.py`):

```json
{"opt": "~/.local/opt/retinue",
 "products": {"<product>": {"version": "0.4.0", "commit": "<sha>",
                            "source": null, "dev": null, "history": []}}}
```

It does **not** replace `gate.pin.json`. The pin lives in the engine and
says which gate this engine works with. `release.json` says which one the
operator adopted. Adoption refuses a gate that differs from the engine's
pin. `dev` names a checkout for one product on purpose: the product runs
from it, and the doctor shows amber. `gate_pin.gate_dir()` resolves
`$RETINUE_GATE_DIR`, then `release.json`, then the engine's sibling folder.

**D4 Canary per product.**
- gate: the existing canary.
- engine: in a scratch XDG and a scratch instance copy, run one
  delegation with a fake model, one `schedule.py rerender --dry-run` and
  `doctor.py --area engine`.
- pets: start the pulse with `--once`.
- cast: validate it against the schema.

A failed canary leaves `current` where it was.

**D5 Python environment, deferred.** The engine, the gate and the pets
pulse are stdlib-only (`dependencies = []`) and run on system `python3`.
`install.py --sync` runs `uv sync --frozen --no-dev` in the final folder,
because a venv holds absolute paths. It is off by default until a product
gains a dependency.

**D7 Generated paths (finding F4), approved by the operator 2026-12-17.**
The engine finds itself through `Path(__file__).resolve()`, so anything
it generates names `<opt>/engine/<version>`, not `current`. Neither
extreme fits:
- (a) re-render units and re-link skills on every adoption: rollback
  is then a re-render too, which can fail half-way;
- (b) stop resolving: a long-running process (the server, the pulse) whose
  code computes sibling paths would, after a flip, start the *new*
  version's scripts from the *old* version's process. That mixes versions.

Proposed: renderers write `<opt>/<product>/current/...` explicitly, taken
from `release.json` and not from `__file__`, into units, skill links and
the instance `bin` link. Running code keeps resolving, so one process
stays on one version. Adoption is then: flip `current`, then restart the
units. Rollback is the same flip back, and no file is regenerated.

**D6 Rollback.** `adopt.py <product> --previous` moves `current` back to
the last adopted version recorded in `release.json` history and restarts
the units. Versions are kept until `install.py prune --keep 3`.

## Risks

- A unit restart during adoption restarts the OpenCode server, which ends
  live sessions. Adoption warns, lists the affected units and needs the
  operator's yes when the server unit is among them.
- Untracked changes in the checkout never reach an install. That is
  intended, but the first install has to start from a clean tag.
- The pets' Windows half (Tauri) is out of scope; only the WSL pulse is
  installed.
