# Proposal (draft, from explore 2026-12-14)

## Why

An instance runs the engine straight from its development checkout:

- systemd units, the instructions' `@` imports, the OpenCode plugin paths
  and the linked skills all point into the source repo;
- that repo is usually on a work branch, so a half-done change is live the
  moment it is saved;
- a session that edits the engine is also run by it.

The gate already has half of the answer: `gate.pin.json` names a tagged
version and commit, and a new gate version is adopted only after it is
proven live. But the gate too runs from its working checkout, so the pin
only says what the checkout should be.

## What Changes

- **Install, then run the install.** `bin/install.py <product> <tag>`
  copies a tagged release into `<opt>/retinue/<product>/<version>/`
  (default `~/.local/opt/retinue/`, read-only after install). The products
  are the engine, the gate, the pets and a cast. A `current` link per
  product names the adopted version.
- **One pin file for all products.** `release.json` lives in the instance
  and holds the version and commit of each product the operator adopted.
  The engine's `gate.pin.json` stays, as the gate version the engine works
  with (design D3, amended). Every unit, import, plugin path and
  skill link resolves through the `current` links, never through a
  checkout.
- **Adopt only after proven live.** `bin/adopt.py <product> <version>`
  does four things in order:
  1. installs the version;
  2. runs the product's canary in a scratch run (the gate canary exists;
     the engine gets a smoke run of a delegation and a schedule render);
  3. if the canary passes, moves the `current` link and restarts the
     affected units;
  4. if the canary fails, leaves the link where it was.

  Rollback moves `current` back.
- **The doctor checks that nothing runs from a checkout.** It goes red when
  a unit, import or plugin path points into a source repo instead of an
  install.
- **A dev mode exists, but is never the default.** The instance may name a
  checkout for one product (`release.json: {"engine": {"dev": "<path>"}}`)
  to try an unreleased change on purpose. The doctor shows it in amber
  while it is set.

## Not in this change

- Moving any source repo or changing any org: that is instance work, in the
  instance's own change.
- Publishing releases anywhere. Tags stay local until the operator pushes
  them.

## Open questions

1. Does the engine run from any folder? `ENGINE_DIR` comes from the
   script's own path (read), and a test from a copied tree is still needed.
   Check paths baked into tests, `link_skills.py` and the plugin's
   `RETINUE_PLUGIN_DIR`.
2. Python dependencies: do installs share one uv environment, or does each
   version get its own?
3. The pets have a Windows half (Tauri). Is it installed per version, or
   only the WSL pulse?

## Impact

- New: `bin/install.py`, `bin/adopt.py`, and a doctor check.
- Changed:
  - `bin/gate_pin.py`, replaced by `release.json`;
  - `bin/oc_service.py`, `oc_serve.py` and `schedule.py` unit rendering;
  - `link_skills.py`;
  - `opencode_gate.py` plugin paths.
- Specs: `engine-instance`, `doctor` and `engine-skills`.
