// ----------------------------------------------------------------------------
//  FILE     persona.ts
//  PURPOSE  Context hook: append the agent's persona card to the system prompt.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     Runs the engine's hooks/persona.py with a Claude SessionStart
//           event and reads hookSpecificOutput.additionalContext.
//  GOTCHA   Fail-quiet, the opposite of the guards (D4): any failure means
//           "no persona", one stderr line, never a throw. A persona is
//           never worth a failed session.
// ----------------------------------------------------------------------------

import { join } from "node:path"
import { runProcess } from "./proc"
import { PLUGIN } from "./product"

// --[ 1. run persona.py ]------------------------------------------------------

export const PERSONA_TIMEOUT_MS = 5_000

// Resolves to the card text, or null on every kind of failure.
export async function personaText(
  engineDir: string,
  cwd: string,
  timeoutMs: number = PERSONA_TIMEOUT_MS,
): Promise<string | null> {
  const event = JSON.stringify({ hook_event_name: "SessionStart", cwd })
  try {
    const res = await runProcess("python3", [join(engineDir, "hooks", "persona.py")], event, timeoutMs)
    if (res.timedOut) throw new Error(`timed out after ${timeoutMs} ms`)
    if (res.code !== 0) throw new Error(`exited ${res.code}`)
    if (res.stdout.trim() === "") throw new Error("printed nothing")
    const text = JSON.parse(res.stdout)?.hookSpecificOutput?.additionalContext
    if (typeof text !== "string" || text.trim() === "") throw new Error("no additionalContext")
    return text
  } catch (err) {
    console.error(`${PLUGIN}: persona skipped, ${(err as Error).message}`)
    return null
  }
}

// --[ 2. context hook ]--------------------------------------------------------
//
// Owns: once-per-session caching. The cache holds the promise, so two
// concurrent first calls share one run; a failed run stays cached as null.

export type ContextInput = { sessionID: string; system: unknown[] }

export function personaContextHook(engineDir: string, cwd: string) {
  const cache = new Map<string, Promise<string | null>>()
  return async (input: ContextInput): Promise<void> => {
    let card = cache.get(input.sessionID)
    if (card === undefined) {
      card = personaText(engineDir, cwd)
      cache.set(input.sessionID, card)
    }
    const text = await card
    if (text !== null) input.system.push({ type: "text", text })
  }
}
