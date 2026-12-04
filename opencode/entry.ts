// ----------------------------------------------------------------------------
//  FILE     entry.ts
//  PURPOSE  Plugin entry OpenCode loads: retinue, after the gate.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  READ     package.json `main` points here. The engine directory is this
//           file's parent's parent, never a constant. The config lists the
//           gate plugin first (bin/opencode_gate.py plugin_list).
// ----------------------------------------------------------------------------

import { resolve } from "node:path"
import { setupRetinue, type RetinueSetupContext } from "./plugin"
import { PLUGIN } from "./product"

const ENGINE_DIR = resolve(import.meta.dir, "..")

export default {
  id: PLUGIN,
  setup: (ctx: RetinueSetupContext) => setupRetinue(ctx, ENGINE_DIR),
}
