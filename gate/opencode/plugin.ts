// ----------------------------------------------------------------------------
//  FILE     plugin.ts
//  PURPOSE  The gate plugin: guards, approvals and the session-check hook.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     Design D3, gate-standalone D4/D8. Every hook(...) is awaited so
//           a failed registration is not silent, and none is caught: the
//           gate does not half-load. Persona, session context and the
//           retinue tools are the engine's plugin (opencode/), which checks
//           in through handle.ts.
// ----------------------------------------------------------------------------

import { approvalChannel, cardLogger, forceAsk, pendingReader, type PermissionApi } from "./approval_channel"
import {
  cardStatus,
  checkToolCall,
  delegatedRun,
  endCover,
  gateConfig,
  isRootSession,
  recordApprovalIfRoot,
  recordCardApproval,
  requiredSessionCheck,
  type GateConfig,
  type PromptInput,
  type SessionInfo,
  type SetupContext,
} from "./gate"
import { publishHandle, sessionGateHook, type GateHandle } from "./handle"
import { PLUGIN } from "./product"

export type PluginSetupContext = SetupContext & {
  tool: SetupContext["tool"] & {
    transform(cb: (editor: any) => void): Promise<unknown>
  }
  session: {
    get(arg: { sessionID: string }): Promise<SessionInfo>
    hook(name: "prompt", cb: (i: PromptInput) => void | Promise<void>): Promise<unknown>
    hook(name: "context", cb: (i: any) => void | Promise<void>): Promise<unknown>
  }
  permission?: PermissionApi
}

// Approval cards (gate-approval-cards): only when the instance turns them on,
// the front-end fence is live, and this OpenCode has a permission API. The
// evaluate hook goes in first, so no card is ever raised without it; if it
// cannot register, cards stay off.
export async function setupCards(ctx: PluginSetupContext, config: GateConfig): Promise<void> {
  const status = await cardStatus(config)
  if (!status.on) {
    if (status.switch && status.fence === false) {
      console.error(`${PLUGIN}: approval cards are on but the front-end fence is open; cards stay off`)
    }
    return
  }
  const permission = ctx.permission
  if (!permission || typeof permission.assert !== "function" || typeof permission.hook !== "function") {
    console.error(`${PLUGIN}: approval cards are on but this OpenCode has no permission API; cards stay off`)
    return
  }
  try {
    await permission.hook("evaluate", forceAsk)
  } catch (err) {
    console.error(`${PLUGIN}: approval cards off, evaluate hook not registered, ${(err as Error).message}`)
    return
  }
  config.cards = approvalChannel({
    permission,
    isRoot: (sessionID) => isRootSession((id) => ctx.session.get({ sessionID: id }), sessionID),
    delegated: delegatedRun,
    record: (draft, sessionID) => recordCardApproval(config, draft, sessionID),
    log: cardLogger(status.log ?? ""),
    pending: pendingReader(status.pending ?? ""),
    ttlMs: (status.ttl_seconds ?? 600) * 1000,
  })
}

export async function setupPlugin(
  ctx: PluginSetupContext,
  engineDir: string,
  handle: GateHandle = publishHandle().handle,
): Promise<void> {
  const config = await gateConfig(ctx, engineDir)
  // Before the tool hook: a card channel that half-loads is simply absent.
  await setupCards(ctx, config)
  await ctx.tool.hook("execute.before", (i) => checkToolCall(config, i))
  // Ends a payload's cover with its run (task 3.2); a failure throws out of setup.
  await ctx.tool.hook("execute.after", (i) => endCover(i))
  await ctx.session.hook("prompt", async (i) => {
    // A summoned session's first message, or a mailbox wake, is an agent's:
    // never an approval.
    // Through the handle: the marks live in the first module copy's set.
    if (handle.isAgentPrompt(i.sessionID)) return
    await recordApprovalIfRoot(config, (sessionID) => ctx.session.get({ sessionID }), i)
  })
  // Session checks other plugins register (handle.ts). Like the tool guards
  // it must not half-load: a failure throws.
  await ctx.session.hook("context", sessionGateHook(handle, ctx.location.directory, requiredSessionCheck))
}
