// ----------------------------------------------------------------------------
//  FILE     agent_text.ts
//  PURPOSE  Text an agent writes into a session: defused, and its prompt marked.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-16
// ----------------------------------------------------------------------------
//  WHY      The summon tool and the mailbox both put agent-written text into
//           a root session as a user prompt. The prompt hook would read an
//           `approve <id>` or `inbox <mode>` line in it as the operator's.
//  READ     Two guards, both needed: the text is defused, and the session is
//           marked while the prompt is sent so the hook skips it entirely.
//  READ     The marks are the gate's (gate/opencode/agent_text.ts): its
//           approval hook reads them. linkGate binds them through the
//           gate's handle; the local set below serves only until then
//           (tests), and setup refuses to finish without the gate.
//  GOTCHA   The hook fires inside `session.prompt()` even for a queued
//           delivery (spike, 2026-11-16, 2.2.7), so a mark held around the
//           call covers it. A later version that fires it on admission
//           would need the mark keyed by message text instead.
// ----------------------------------------------------------------------------

// The same shapes as gate/record_approval.py APPROVE_LINE and bin/mailbox.py
// APPROVAL_LINE / MODE_LINE.
const APPROVAL_LINE = /^(\s*)(approve\s+[0-9a-f]{12}\s*)$/gim
export const MODE_LINE = /^\s*inbox\s+(hold|accept|refuse)\s*$/im
const MODE_LINES = /^(\s*)(inbox\s+(?:hold|accept|refuse)\s*)$/gim
export const DEFUSED_PREFIX = "(quoted by an agent, not an approval) "
export const DEFUSED_MODE_PREFIX = "(quoted by an agent, not a mode change) "

export function defuseApprovals(text: string): string {
  return text.replace(APPROVAL_LINE, (_m, lead: string, rest: string) => `${lead}${DEFUSED_PREFIX}${rest}`)
}

export function defuseAgentText(text: string): string {
  return defuseApprovals(text).replace(
    MODE_LINES,
    (_m, lead: string, rest: string) => `${lead}${DEFUSED_MODE_PREFIX}${rest}`,
  )
}

// Sessions whose prompt an agent is sending right now, with a count so two
// overlapping sends to one session don't unmark each other.
const agentPrompts = new Map<string, number>()

function localIsAgentPrompt(sessionID: string): boolean {
  return (agentPrompts.get(sessionID) ?? 0) > 0
}

async function localAsAgentPrompt<T>(sessionID: string, send: () => Promise<T>): Promise<T> {
  agentPrompts.set(sessionID, (agentPrompts.get(sessionID) ?? 0) + 1)
  try {
    return await send()
  } finally {
    const left = (agentPrompts.get(sessionID) ?? 1) - 1
    if (left > 0) agentPrompts.set(sessionID, left)
    else agentPrompts.delete(sessionID)
  }
}

export type Marks = {
  isAgentPrompt(sessionID: string): boolean
  asAgentPrompt<T>(sessionID: string, send: () => Promise<T>): Promise<T>
}

let marks: Marks = { isAgentPrompt: localIsAgentPrompt, asAgentPrompt: localAsAgentPrompt }

export function bindMarks(bound: Marks): void {
  marks = bound
}

export function isAgentPrompt(sessionID: string): boolean {
  return marks.isAgentPrompt(sessionID)
}

export function asAgentPrompt<T>(sessionID: string, send: () => Promise<T>): Promise<T> {
  return marks.asAgentPrompt(sessionID, send)
}
