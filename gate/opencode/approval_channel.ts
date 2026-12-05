// ----------------------------------------------------------------------------
//  FILE     approval_channel.ts
//  PURPOSE  A gate block with a draft id becomes a permission card (Approve /
//           Decline) in an interactive root session.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  READ     gate-approval-cards design. A granted card records the approval
//           through record_approval.py, exactly as a typed `approve <id>`;
//           the caller then runs the guards again, which consume it. The
//           card's input is built here from the draft the gate raised, never
//           from model text.
//  GOTCHA   OpenCode 2.2.7 Permission.assert: resolves on once/always, throws
//           on reject (and a reject also rejects every other pending request
//           of that session). An "always" answer saves rules only for the
//           request's `save` list, which a card never sets; the evaluate hook
//           below forces `ask` anyway, so a saved rule is never consulted.
//  GOTCHA   No card where nobody can answer: a delegated or scheduled run (the
//           run marker), a child session (parentID), or a session OpenCode
//           runs unattended (assert denies; the block applies as today).
// ----------------------------------------------------------------------------

import { appendFileSync, mkdirSync, readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { NAME } from "./product"
import type { ExecuteInput } from "./gate"

export const CARD_ACTION = `${NAME}.approve`
const DRAFT_IN_REASON = /draft id ([0-9a-f]{12})\b/
// OpenCode's own refusals of the card itself: deny rules or nobody present.
const NO_CARD = /Permission denied|nobody is present/i
// What the guards say when a card will answer (CARD_MARK in gate/common.py).
const CARD_MARK = "on the approval card"

export type CardOutcome = "granted" | "declined" | "expired" | "unavailable" | "shared"

// What the card log says a card was for (card-log-type): the shape the guard
// recorded in the draft's pending record, never the command or its content.
export type CardAbout = { session: string; kind?: string; tool?: string; folder?: string }

export type EvaluateInput = { action: string; effect: string; message?: string }

export type PermissionApi = {
  assert(arg: {
    sessionID: string
    action: string
    resources: string[]
    source?: { type: "tool"; messageID: string; id: string }
  }): Promise<unknown>
  hook(name: "evaluate", cb: (p: EvaluateInput) => void | Promise<void>): Promise<unknown>
  list?(arg: { sessionID: string }): Promise<unknown>
  reply?(arg: { sessionID: string; requestID: string; decision: "reject"; message?: string }): Promise<unknown>
}

export type ChannelDeps = {
  permission: PermissionApi
  isRoot(sessionID: string): Promise<boolean>
  delegated(): boolean
  record(draft: string, sessionID: string): Promise<void>
  log(draft: string, outcome: CardOutcome, about?: CardAbout): void
  /** The draft's pending record, read when its card is raised (approving removes it). */
  pending?(draft: string): Omit<CardAbout, "session"> | null
  ttlMs: number
}

export type CardChannel = {
  /** True: approval recorded, run the guards again. False: throw the block. */
  offer(i: ExecuteInput, block: Error): Promise<boolean>
}

// The evaluate hook: a card is always asked, whatever rules or saved
// "always" answers exist. Other actions are left alone.
export function forceAsk(p: EvaluateInput): void {
  if (p.action === CARD_ACTION && p.effect !== "deny") p.effect = "ask"
}

// A block told the agent a card would answer, but none can be shown (cards
// off, fence open, child session, no one present): give the typed form as the
// stated fallback, so the agent never waits for a card that will not come.
export function withTypedFallback(block: Error): Error {
  const draft = draftOf(block.message)
  if (draft === null || !block.message.includes(CARD_MARK)) return block
  const fallback = new Error(
    `${block.message} No card can be shown in this session: the operator may reply \`approve ${draft}\`, ` +
      "then retry the identical call.",
  )
  fallback.stack = block.stack
  return fallback
}

export function draftOf(reason: string): string | null {
  return DRAFT_IN_REASON.exec(reason)?.[1] ?? null
}

// The exact call, as the operator must read it.
export function callText(i: ExecuteInput): string {
  const input = (i.input ?? {}) as Record<string, unknown>
  for (const key of ["command", "code"]) {
    if (typeof input[key] === "string") return input[key] as string
  }
  return JSON.stringify(input)
}

export function cardText(draft: string, i: ExecuteInput): string {
  return `draft ${draft}: ${i.tool}: ${callText(i)}`
}

function gateName(reason: string): string {
  const at = reason.indexOf(":")
  return at > 0 && at < 40 ? reason.slice(0, at) : "gate"
}

function requestsOf(listed: unknown): Array<{ id?: string; action?: string; resources?: string[] }> {
  if (Array.isArray(listed)) return listed
  const data = (listed as { data?: unknown } | null)?.data
  return Array.isArray(data) ? data : []
}

// An expired card is withdrawn so the front-end stops showing it.
async function withdraw(permission: PermissionApi, sessionID: string, resource: string): Promise<void> {
  if (!permission.list || !permission.reply) return
  try {
    const pending = requestsOf(await permission.list({ sessionID }))
    for (const request of pending) {
      if (request.action !== CARD_ACTION || request.resources?.[0] !== resource || !request.id) continue
      await permission.reply({ sessionID, requestID: request.id, decision: "reject", message: "expired" })
    }
  } catch {
    // the call is refused either way; a card left showing is answered in vain
  }
}

// The log's fields never decide anything: a reader that fails logs the session only.
function aboutOf(deps: ChannelDeps, draft: string, session: string): CardAbout {
  let found: Omit<CardAbout, "session"> | null = null
  try {
    found = deps.pending?.(draft) ?? null
  } catch {
    found = null
  }
  return { ...(found ?? {}), session }
}

export function approvalChannel(deps: ChannelDeps): CardChannel {
  // One card per draft and session at a time (design D6).
  const pending = new Map<string, Promise<unknown>>()

  return {
    async offer(i, block) {
      const draft = draftOf(block.message)
      const sessionID = i.sessionID
      if (draft === null || !sessionID || deps.delegated()) return false
      if (!(await deps.isRoot(sessionID))) return false
      const key = `${sessionID}\n${draft}`
      const about = aboutOf(deps, draft, sessionID)
      const log = (outcome: CardOutcome) => deps.log(draft, outcome, about)
      const open = pending.get(key)
      if (open !== undefined) {
        // One answer releases one call: an identical call waits, then keeps
        // the block with its draft id.
        await open.catch(() => {})
        log("shared")
        return false
      }
      const resource = cardText(draft, i)
      const source =
        i.messageID && i.id ? { source: { type: "tool" as const, messageID: i.messageID, id: i.id } } : {}
      const asked = deps.permission.assert({ sessionID, action: CARD_ACTION, resources: [resource], ...source })
      pending.set(key, asked)
      let timer: ReturnType<typeof setTimeout> | undefined
      const expiry = new Promise<"expired">((resolve) => {
        timer = setTimeout(() => resolve("expired"), deps.ttlMs)
      })
      let answer: unknown
      try {
        answer = await Promise.race([asked.then(() => "granted" as const), expiry])
      } catch (err) {
        answer = err
      } finally {
        clearTimeout(timer)
        pending.delete(key)
      }
      const gate = gateName(block.message)
      if (answer === "granted") {
        await deps.record(draft, sessionID)
        log("granted")
        return true
      }
      if (answer === "expired") {
        asked.catch(() => {})
        await withdraw(deps.permission, sessionID, resource)
        log("expired")
        throw new Error(
          `${gate}: approval card for draft ${draft} expired unanswered. Retry the identical call to raise ` +
            `a new card and wait for it; do not relay a code. If no card appears, the operator may reply ` +
            `\`approve ${draft}\` instead.`,
        )
      }
      const message = String((answer as Error)?.message ?? answer)
      if (NO_CARD.test(message)) {
        log("unavailable")
        return false
      }
      log("declined")
      throw new Error(`${gate}: the operator declined draft ${draft} on its card. Do not retry it unasked.`)
    },
  }
}

// The plugin's log writer: one JSON line per outcome; a write failure loses
// a doctor count, never the decision.
export function cardLogger(path: string): (draft: string, outcome: CardOutcome, about?: CardAbout) => void {
  return (draft, outcome, about) => {
    try {
      mkdirSync(dirname(path), { recursive: true, mode: 0o700 })
      const entry = { at: Date.now() / 1000, draft, outcome, ...pick(about) }
      appendFileSync(path, JSON.stringify(entry) + "\n")
    } catch {
      // see above
    }
  }
}

// Only the named fields, and only strings: a record with more never adds it.
function pick(about?: CardAbout): Partial<CardAbout> {
  const out: Partial<CardAbout> = {}
  for (const key of ["kind", "tool", "folder", "session"] as const) {
    const value = about?.[key]
    if (typeof value === "string" && value) out[key] = value
  }
  return out
}

// The plugin's pending reader: the guard's record for a draft (common.py
// record_pending: cwd, tool, target, at), or null when it can't be read.
export function pendingReader(dir: string): (draft: string) => Omit<CardAbout, "session"> | null {
  return (draft) => {
    if (!dir || !/^[0-9a-f]{12}$/.test(draft)) return null
    try {
      const record = JSON.parse(readFileSync(join(dir, `${draft}.json`), "utf8"))
      if (record === null || typeof record !== "object") return null
      const text = (v: unknown) => (typeof v === "string" && v ? v : undefined)
      return { kind: text(record.target), tool: text(record.tool), folder: text(record.cwd) }
    } catch {
      return null
    }
  }
}
