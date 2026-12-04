// ----------------------------------------------------------------------------
//  FILE     entry.ts
//  PURPOSE  Plugin entry OpenCode loads: the retinue gate.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     The hooks are joined in plugin.ts. package.json `main` points
//           here. The handle (handle.ts) is published on import, so a plugin
//           set up alongside finds it at once and awaits `ready`, which
//           settles with this setup. The engine directory is derived
//           from this file's own location (gate/opencode/ -> two up), never
//           a constant: the folder moves with the engine checkout.
// ----------------------------------------------------------------------------

import { resolve } from "node:path"
import { publishHandle } from "./handle"
import { setupPlugin, type PluginSetupContext } from "./plugin"
import { PLUGIN } from "./product"

const ENGINE_DIR = resolve(import.meta.dir, "../..")
const published = publishHandle()

export default {
  id: PLUGIN,
  setup: async (ctx: PluginSetupContext) => {
    try {
      await setupPlugin(ctx, ENGINE_DIR, published.handle)
    } catch (err) {
      published.settle(err as Error)
      throw err
    }
    published.settle()
  },
}
