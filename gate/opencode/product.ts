// ----------------------------------------------------------------------------
//  FILE     product.ts
//  PURPOSE  The product's name, and the plugin identifiers derived from it.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-21
// ----------------------------------------------------------------------------
//  WHY      Twin of bin/product.py: tool ids, plugin ids, env names and the
//           instance pointer carry the name, built here and nowhere else.
//           tests/test_product.py keeps the two files equal.
// ----------------------------------------------------------------------------

export const NAME = "retinue"
export const ENV_PREFIX = NAME.toUpperCase() + "_"
export const UNIT_PREFIX = NAME + "-"
export const TOOL_PREFIX = NAME + "_"

/** An environment variable: env("AGENT") is `<NAME>_AGENT`. */
export const env = (name: string): string => ENV_PREFIX + name
/** A dashed id (plugin, log prefix, entry key): unit("gate"). */
export const unit = (name: string): string => UNIT_PREFIX + name
/** An OpenCode plugin tool id: tool("spawn"). */
export const tool = (name: string): string => TOOL_PREFIX + name

/** The gate plugin's id, also the prefix of its log lines. */
export const PLUGIN = unit("gate")

// The plugin's tool suffixes, in the order the plugin registers them.
export const TOOLS = ["spawn", "close", "message", "inbox", "await", "task", "knowledge"] as const
