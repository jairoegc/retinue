// ----------------------------------------------------------------------------
//  FILE     session_registry.ts
//  PURPOSE  Report each root session: folder, title, mark, busy or idle.
//  PART OF  retinue (opencode)
//  CREATED  2026-12-28
// ----------------------------------------------------------------------------
//  WHY      The engine reads these with OpenCode off (est-6 D2).
//           bin/session_records.py keeps them.
//  READ     Busy at a turn's first model call, idle when session.wait returns.
//  GOTCHA   A failed report is logged, never thrown: a missing record delays
//           mail, it must not stop a session.
// ----------------------------------------------------------------------------

import { join } from "node:path"
import { runProcess } from "./proc"
import { PLUGIN } from "./product"

export const REPORT_TIMEOUT_MS = 15_000
export const MARK_RE = /\[front-mark:([0-9a-f]{16})\]/

export type Report = (record: Record<string, unknown>) => Promise<void>

export type RegistryContext = {
  session: {
    get(arg: { sessionID: string }): Promise<any>
    wait?(arg: { sessionID: string }): Promise<unknown>
    hook(name: string, cb: (i: any) => void | Promise<void>): Promise<unknown>
  }
}

export function pythonReport(engineDir: string): Report {
  return async (record) => {
    const res = await runProcess(
      "python3",
      [join(engineDir, "bin", "session_records.py")],
      JSON.stringify(record),
      REPORT_TIMEOUT_MS,
    )
    if (res.timedOut || res.code !== 0) throw new Error(res.stderr.trim().slice(0, 200) || "no answer")
  }
}

// Returns the prompt hook's part, so one "prompt" hook can serve all.
export async function registerSessionRegistry(
  ctx: RegistryContext,
  report: Report,
): Promise<(i: { sessionID: string; prompt?: { text?: string } }) => void> {
  const marks = new Map<string, string>()
  const busy = new Set<string>()

  const send = async (sessionID: string, isBusy: boolean) => {
    const info = await ctx.session.get({ sessionID })
    const folder = info?.location?.directory
    if (!folder) return
    const mark = marks.get(sessionID)
    await report({
      session: sessionID,
      folder,
      title: info?.title ?? "",
      busy: isBusy,
      pid: process.pid,
      // Children too: their spend counts, though they never receive mail.
      parent: info.parentID,
      tokens: info.tokens,
      cost: info.cost,
      model: info.model,
      created: info.time?.created ? Math.floor(info.time.created / 1000) : undefined,
      ...(mark ? { mark } : {}),
    })
  }
  const safely = async (sessionID: string, isBusy: boolean) => {
    try {
      await send(sessionID, isBusy)
    } catch (err) {
      console.error(`${PLUGIN}: session record not written, ${(err as Error).message}`)
    }
  }

  await ctx.session.hook("context", async (i) => {
    const { sessionID } = i
    // Without wait() nothing would ever say idle.
    if (!ctx.session.wait || busy.has(sessionID)) return
    busy.add(sessionID)
    await safely(sessionID, true)
    void ctx.session
      .wait({ sessionID })
      .catch(() => undefined)
      .then(() => {
        busy.delete(sessionID)
        return safely(sessionID, false)
      })
  })

  return (i) => {
    const found = i.prompt?.text?.match(MARK_RE)
    if (found) marks.set(i.sessionID, found[1]!)
  }
}
