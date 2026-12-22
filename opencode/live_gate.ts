// ----------------------------------------------------------------------------
//  FILE     live_gate.ts
//  PURPOSE  The gate the engine runs with, for the engine's own tests of the
//           gate plugin (cover.test.ts, unknown_tools.test.ts).
//  PART OF  retinue (opencode)
//  CREATED  2026-12-21
// ----------------------------------------------------------------------------
//  WHY      engine-release-install 4.4: the engine carries no gate of its
//           own. These tests exercise the real gate: $RETINUE_GATE_DIR, else
//           the one bin/gate_pin.py resolves (release.json, else the checkout
//           beside the engine). Never loaded by the plugin itself.
// ----------------------------------------------------------------------------

import { spawnSync } from "node:child_process"
import { existsSync } from "node:fs"
import { dirname, join, resolve } from "node:path"

export const ENGINE = resolve(import.meta.dir, "..")

function findGate(): string {
  const set = process.env.RETINUE_GATE_DIR
  if (set) return resolve(set)
  const done = spawnSync("python3", [join(ENGINE, "bin", "gate_pin.py"), "dir"], { encoding: "utf8" })
  if (done.status !== 0) throw new Error(`gate_pin.py dir failed: ${done.stderr}`)
  return dirname(done.stdout.trim())
}

// The gate's root: its guards are <GATE>/gate/*.py (GateConfig.engineDir).
export const GATE = findGate()
if (!existsSync(join(GATE, "gate", "common.py"))) {
  throw new Error(`no gate at ${GATE}: adopt one or set RETINUE_GATE_DIR`)
}

export const gate = await import(join(GATE, "gate", "opencode", "gate.ts"))
export const product = await import(join(GATE, "gate", "opencode", "product.ts"))
