// ----------------------------------------------------------------------------
//  FILE     handle.ts
//  PURPOSE  What the gate plugin shares with plugins that load after it.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  WHY      gate-standalone D4/D8: retinue's plugin is a separate module
//           graph, so it cannot import the gate's in-memory state. The gate
//           publishes one handle per process on globalThis; a plugin that
//           finds none, or whose whenReady() rejects, refuses to load.
//  READ     Two things cross: the agent-prompt marks (the approval hook
//           skips a prompt an agent is sending) and the session checks (a
//           plugin's per-session verdict, run inside the gate's own context
//           hook so a missing plugin refuses sessions instead of opening
//           them).
//  GOTCHA   `opencode serve` sets plugins up once per project folder, each
//           from its own module copy, several at once (probe 2026-11-29: four
//           folders, three refused under v1). So the first copy's handle is
//           reused, never replaced; checks are keyed by folder; marks are
//           read through the handle, not this copy's module.
//  GOTCHA   Plugins in one OpenCode process share globalThis; any plugin
//           there is trusted code already, so the handle is no boundary.
// ----------------------------------------------------------------------------

import { asAgentPrompt, isAgentPrompt } from "./agent_text"

export const HANDLE_KEY = Symbol.for("retinue-gate/handle")
export const HANDLE_VERSION = 2

export type SessionCheck = (input: any) => Promise<void>

export type GateHandle = {
  version: number
  // Resolves once any gate setup in this process has succeeded; rejects
  // while none has and the latest one failed; waits while one is running.
  whenReady(): Promise<void>
  asAgentPrompt: typeof asAgentPrompt
  isAgentPrompt: typeof isAgentPrompt
  registerSessionCheck(name: string, directory: string, check: SessionCheck): void
  sessionChecks(directory: string): [string, SessionCheck][]
}

export type Published = { handle: GateHandle; settle(err?: Error): void }

type State = { succeeded: boolean; failure: Error | null; waiters: [() => void, (e: Error) => void][] }

function newHandle(state: State): GateHandle {
  const checks = new Map<string, Map<string, SessionCheck>>()
  return {
    version: HANDLE_VERSION,
    whenReady() {
      if (state.succeeded) return Promise.resolve()
      if (state.failure) return Promise.reject(state.failure)
      return new Promise((resolve, reject) => state.waiters.push([resolve, reject]))
    },
    asAgentPrompt,
    isAgentPrompt,
    registerSessionCheck(name, directory, check) {
      if (!checks.has(directory)) checks.set(directory, new Map())
      checks.get(directory)!.set(name, check)
    },
    sessionChecks: (directory) => [...(checks.get(directory)?.entries() ?? [])],
  }
}

const STATE = Symbol.for("retinue-gate/handle-state")

// Called once per entry import, so once per module copy. The first copy in a
// process creates the handle; later copies join it. `settle` reports one
// setup's outcome.
export function publishHandle(target: any = globalThis): Published {
  let handle = target[HANDLE_KEY] as GateHandle | undefined
  let state = target[STATE] as State | undefined
  if (!handle || handle.version !== HANDLE_VERSION || !state) {
    state = { succeeded: false, failure: null, waiters: [] }
    handle = newHandle(state)
    target[HANDLE_KEY] = handle
    target[STATE] = state
  }
  const shared = state
  return {
    handle,
    settle(err) {
      if (shared.succeeded) return
      if (err) {
        shared.failure = err
        for (const [, reject] of shared.waiters.splice(0)) reject(err)
        return
      }
      shared.succeeded = true
      shared.failure = null
      for (const [resolve] of shared.waiters.splice(0)) resolve()
    },
  }
}

export function findHandle(target: any = globalThis): GateHandle | undefined {
  const found = target[HANDLE_KEY]
  return found && found.version === HANDLE_VERSION ? (found as GateHandle) : undefined
}

// The gate's context hook for one folder. Every check registered for that
// folder runs, in registration order, policy or not; any throw refuses the
// session. `required` names the plugin whose check must be among them (the
// policy's `session_check`), or null for none: without it the session is
// refused, not opened.
export function sessionGateHook(handle: GateHandle, directory: string, required: () => string | null) {
  return async (input: any): Promise<void> => {
    const checks = handle.sessionChecks(directory)
    const name = required()
    if (name !== null && !checks.some(([n]) => n === name)) {
      throw new Error(`Session refused: the ${name} plugin is not loaded, so its session check cannot run`)
    }
    for (const [, check] of checks) await check(input)
  }
}
