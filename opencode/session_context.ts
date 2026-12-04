// ----------------------------------------------------------------------------
//  FILE     session_context.ts
//  PURPOSE  Context hook: refuse an unapproved session, else add its rules.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-11
// ----------------------------------------------------------------------------
//  READ     Runs the engine's hooks/session_context.py with {cwd, model} and
//           reads {allowed, reason, text}. A thrown error from a context
//           hook stops the model call and reaches the client (NOTES 1.1).
//  GOTCHA   Fail CLOSED, the opposite of persona.ts: a crash, timeout or
//           unreadable answer throws. A failed run stays cached as a
//           rejection, so the session keeps being refused.
// ----------------------------------------------------------------------------

import { join } from "node:path"
import { runProcess } from "./proc"
import { PLUGIN } from "./product"

// --[ 1. run session_context.py ]----------------------------------------------

export const SESSION_CONTEXT_TIMEOUT_MS = 30_000

export type ModelRef = { providerID: string; id: string }
export type SessionVerdict = { allowed: boolean; reason: string; text: string }

// Resolves to the verdict; rejects on every kind of failure.
export async function sessionVerdict(
  engineDir: string,
  cwd: string,
  model: ModelRef,
  timeoutMs: number = SESSION_CONTEXT_TIMEOUT_MS,
): Promise<SessionVerdict> {
  const event = JSON.stringify({ cwd, model: { providerID: model.providerID, id: model.id } })
  const res = await runProcess("python3", [join(engineDir, "hooks", "session_context.py")], event, timeoutMs)
  if (res.timedOut) throw new Error(`session context timed out after ${timeoutMs} ms`)
  if (res.code !== 0) throw new Error(`session context exited ${res.code}`)
  let out: any
  try {
    out = JSON.parse(res.stdout)
  } catch {
    throw new Error("session context printed invalid JSON")
  }
  if (typeof out?.allowed !== "boolean" || typeof out?.reason !== "string" || typeof out?.text !== "string") {
    throw new Error("session context answer has the wrong shape")
  }
  return out
}

// --[ 2. context hook ]--------------------------------------------------------
//
// Owns: one script run per session and model (a session can switch model, and
// the approval is per provider). The cache holds the promise, so concurrent
// first calls share one run. Hands the rules text to the system prompt.

export type SessionContextInput = {
  sessionID: string
  model: ModelRef
  system: unknown[]
}

// --[ 3. identity ]------------------------------------------------------------
//
// The model that answered is the one the money follows, and the server's list
// does not carry it. One note per session and model, after the call is allowed:
// a refused session is not a participant and leaves no line.

export const IDENTITY_TIMEOUT_MS = 3_000

export async function noteIdentity(
  engineDir: string,
  sessionID: string,
  model: ModelRef,
  timeoutMs: number = IDENTITY_TIMEOUT_MS,
): Promise<boolean> {
  try {
    const res = await runProcess(
      "python3",
      [join(engineDir, "bin", "session_identity.py"), "note", sessionID,
        "--provider", model.providerID, "--model", model.id],
      "",
      timeoutMs,
    )
    if (res.timedOut || res.code !== 0) throw new Error(`exited ${res.code}: ${res.stderr.trim().slice(0, 120)}`)
    return true
  } catch (err) {
    // An observation is never worth a failed model call.
    console.error(`${PLUGIN}: identity not recorded, ${(err as Error).message}`)
    return false
  }
}

export function sessionContextHook(engineDir: string, cwd: string) {
  const cache = new Map<string, Promise<SessionVerdict>>()
  const identityCache = new Set<string>()
  return async (input: SessionContextInput): Promise<void> => {
    const key = `${input.sessionID}\u0000${input.model?.providerID}/${input.model?.id}`
    let pending = cache.get(key)
    if (pending === undefined) {
      pending = sessionVerdict(engineDir, cwd, input.model)
      cache.set(key, pending)
    }
    const verdict = await pending
    if (!verdict.allowed) throw new Error(`Session refused: ${verdict.reason}`)
    if (verdict.text !== "") input.system.push({ type: "text", text: verdict.text })
    // After the allow, never before, and once per session and model.
    const noted = `${input.sessionID}\u0000${key}`
    if (!identityCache.has(noted)) {
      identityCache.add(noted)
      void noteIdentity(engineDir, input.sessionID, input.model)
    }
  }
}
