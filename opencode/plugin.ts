// ----------------------------------------------------------------------------
//  FILE     plugin.ts
//  PURPOSE  The retinue plugin: session context, persona and retinue's tools.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  READ     gate-standalone D4/D8. Setup first links the gate (gate_link.ts)
//           and throws without it. The session check is handed to the gate,
//           which runs it inside its own context hook and refuses sessions
//           when the policy names this plugin and the check is missing. The
//           rest is convenience: a failure is reported, not thrown, so a
//           version that cannot register a tool still gives gated sessions.
// ----------------------------------------------------------------------------

import { isAgentPrompt } from "./agent_text"
import { linkGate, type GateLink } from "./gate_link"
import { registerKnowledge } from "./knowledge"
import { modeDeps, pythonApi as mailApi, recordModeIfOperator, registerMailbox, type MailboxHandle } from "./mailbox"
import { personaContextHook } from "./persona"
import { NAME, PLUGIN } from "./product"
import { BOX_ENV, pythonGuard, registerSessionBox } from "./session_box"
import { sessionContextHook } from "./session_context"
import { pythonReport, registerSessionRegistry } from "./session_registry"
import { registerSpawn } from "./spawn"

export type RetinueSetupContext = {
  location: { directory: string }
  session: {
    get(arg: { sessionID: string }): Promise<unknown>
    hook(name: string, cb: (i: any) => void | Promise<void>): Promise<unknown>
  }
  [key: string]: any
}

export async function setupRetinue(
  ctx: RetinueSetupContext,
  engineDir: string,
  link: () => Promise<GateLink> = linkGate,
): Promise<void> {
  const gate = await link()
  // Before the session check and not caught: a boxed server whose path check
  // cannot register must not have its sessions accepted.
  if (process.env[BOX_ENV]) await registerSessionBox(ctx as any, pythonGuard(engineDir))
  // Keyed by folder: `opencode serve` sets this plugin up once per folder.
  gate.registerSessionCheck(NAME, ctx.location.directory, sessionContextHook(engineDir, ctx.location.directory))
  try {
    await ctx.session.hook("context", personaContextHook(engineDir, ctx.location.directory))
  } catch (err) {
    console.error(`${PLUGIN}: persona hook not registered, ${(err as Error).message}`)
  }
  let notePrompt: (i: any) => void = () => {}
  try {
    notePrompt = await registerSessionRegistry(ctx as any, pythonReport(engineDir))
  } catch (err) {
    console.error(`${PLUGIN}: session registry not registered, ${(err as Error).message}`)
  }
  let mailbox: MailboxHandle | null = null
  const modes = modeDeps(ctx as any, engineDir)
  try {
    await ctx.session.hook("prompt", async (i) => {
      // Before the agent check: a front-end's first message is an agent's.
      notePrompt(i)
      // A summoned session's first message, or a mailbox wake, is an agent's:
      // never a mode change.
      if (isAgentPrompt(i.sessionID)) return
      try {
        if (await recordModeIfOperator(modes, i)) await mailbox?.delivery.run()
      } catch (err) {
        console.error(`${PLUGIN}: inbox mode not recorded, ${(err as Error).message}`)
      }
    })
  } catch (err) {
    console.error(`${PLUGIN}: inbox mode hook not registered, ${(err as Error).message}`)
  }
  try {
    await registerSpawn(ctx as any, engineDir, "python3", mailApi(engineDir))
  } catch (err) {
    console.error(`${PLUGIN}: summon tool not registered, ${(err as Error).message}`)
  }
  // Messages wait in the store until a version can deliver.
  try {
    mailbox = await registerMailbox(ctx as any, engineDir)
  } catch (err) {
    console.error(`${PLUGIN}: mailbox not registered, ${(err as Error).message}`)
  }
  try {
    await registerKnowledge(ctx as any, engineDir)
  } catch (err) {
    console.error(`${PLUGIN}: knowledge tool not registered, ${(err as Error).message}`)
  }
}
