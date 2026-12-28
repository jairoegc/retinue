// ----------------------------------------------------------------------------
//  FILE     session_box.ts
//  PURPOSE  Record each session's folder and check the paths of its tools.
//  PART OF  retinue (opencode)
//  CREATED  2026-12-28
// ----------------------------------------------------------------------------
//  WHY      The shell wrapper boxes commands by the session's recorded folder;
//           file tools run inside this process, so their paths are checked
//           here (est-11 D1, D3). bin/session_guard.py decides.
//  READ     Registered only when the server starts with the box on (BOX_ENV).
//  GOTCHA   Fail closed: an answer that cannot be had refuses the call. A
//           registration error is not caught, so the plugin fails as a whole.
// ----------------------------------------------------------------------------

import { join } from "node:path"
import { runProcess } from "./proc"
import { PLUGIN } from "./product"

export const BOX_ENV = `${PLUGIN.toUpperCase()}_SESSION_BOX`
export const GUARD_TIMEOUT_MS = 30_000
const MAX_DEPTH = 8

// The tools whose paths are judged; session_guard.TOOLS says how.
export const PATH_TOOLS = new Set([
  "read", "glob", "grep", "edit", "write", "patch", "apply_patch",
  "generate_image", "generate_video", "browser_tabs_open",
  "opencode_session_move", "opencode_session_create",
])

type Info = { parentID?: string; location?: { directory?: string } } | null | undefined
export type Ask = (request: Record<string, unknown>) => Promise<{ allowed: boolean; reason: string }>

export type BoxContext = {
  session: {
    get(arg: { sessionID: string }): Promise<unknown>
    hook(name: string, cb: (i: any) => void | Promise<void>): Promise<unknown>
  }
  tool: { hook(name: string, cb: (i: any) => void | Promise<void>): Promise<unknown> }
}

export function pythonGuard(engineDir: string): Ask {
  return async (request) => {
    const res = await runProcess(
      "python3",
      [join(engineDir, "bin", "session_guard.py")],
      JSON.stringify(request),
      GUARD_TIMEOUT_MS,
    )
    if (res.timedOut || res.code !== 0) throw new Error("the session guard did not answer")
    const out = JSON.parse(res.stdout)
    if (typeof out?.allowed !== "boolean") throw new Error("the session guard answered nonsense")
    return out
  }
}

export async function registerSessionBox(ctx: BoxContext, ask: Ask): Promise<void> {
  const recorded = new Set<string>()

  const info = async (sessionID: string) => (await ctx.session.get({ sessionID })) as Info

  // Parents first: a child takes its parent's folder.
  const record = async (sessionID: string, depth = 0): Promise<void> => {
    if (recorded.has(sessionID)) return
    if (depth > MAX_DEPTH) throw new Error("session ancestry is too deep")
    const found = await info(sessionID)
    const folder = found?.location?.directory
    if (!folder) throw new Error("the session has no folder")
    if (found?.parentID) await record(found.parentID, depth + 1)
    const answer = await ask({ action: "record", session: sessionID, folder, parent: found?.parentID })
    if (!answer.allowed) throw new Error(answer.reason)
    recorded.add(sessionID)
  }

  await ctx.session.hook("context", async (i) => {
    try {
      await record(i.sessionID)
    } catch (err) {
      // Without a record the shell wrapper refuses the session's commands.
      console.error(`${PLUGIN}: session not recorded, ${(err as Error).message}`)
    }
  })

  await ctx.tool.hook("execute.before", async (i) => {
    if (!PATH_TOOLS.has(i.tool)) return
    await record(i.sessionID)
    const answer = await ask({
      action: "check",
      session: i.sessionID,
      tool: i.tool,
      input: i.input,
      cwd: (await info(i.sessionID))?.location?.directory,
    })
    if (!answer.allowed) throw new Error(`session box: ${answer.reason}`)
  })
}
