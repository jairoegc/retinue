// ----------------------------------------------------------------------------
//  FILE     gate_link.ts
//  PURPOSE  Find the gate plugin's handle, or refuse to load.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  WHY      gate-standalone D4: retinue's tools must never run ungated. The
//           gate publishes one handle per process on globalThis
//           (gate/opencode/handle.ts); whenReady() resolves once a gate
//           setup has succeeded. No handle, another version, or a failed
//           gate setup, and this plugin throws out of its own setup.
//  GOTCHA   The key and version are repeated here, not imported: the gate
//           ships apart from the engine, and the handle is the contract.
// ----------------------------------------------------------------------------

import { bindMarks, type Marks } from "./agent_text"

export const HANDLE_KEY = Symbol.for("retinue-gate/handle")
export const HANDLE_VERSION = 2

export type GateLink = Marks & {
  version: number
  whenReady(): Promise<void>
  registerSessionCheck(name: string, directory: string, check: (input: any) => Promise<void>): void
}

export async function linkGate(target: any = globalThis): Promise<GateLink> {
  const handle = target[HANDLE_KEY]
  if (!handle) throw new Error("the gate plugin is not loaded; list it before this one")
  if (handle.version !== HANDLE_VERSION) {
    throw new Error(`the gate plugin's handle is version ${handle.version}, this plugin needs ${HANDLE_VERSION}`)
  }
  try {
    await handle.whenReady()
  } catch (err) {
    throw new Error(`the gate plugin failed to load: ${(err as Error).message}`)
  }
  bindMarks(handle)
  return handle as GateLink
}
