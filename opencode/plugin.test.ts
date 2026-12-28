// ----------------------------------------------------------------------------
//  FILE     plugin.test.ts
//  PURPOSE  Tests for plugin.ts and gate_link.ts: no gate, no retinue plugin.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  READ     A fake handle stands in for the gate's (gate/opencode/handle.ts).
//           Fake engine dir: persona.py prints a card, session_context.py a
//           verdict. HOME is a temp dir.
// ----------------------------------------------------------------------------

import { expect, spyOn, test } from "bun:test"
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { asAgentPrompt, isAgentPrompt } from "./agent_text"
import entry from "./entry"
import { HANDLE_KEY, linkGate } from "./gate_link"
import { setupRetinue } from "./plugin"
import { PLUGIN } from "./product"

const tmp = mkdtempSync(join(tmpdir(), "retinue-plugin-test-"))
process.env.HOME = tmp

function fakeEngine(allowed = true): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "hooks"))
  writeFileSync(
    join(dir, "hooks", "persona.py"),
    `import json;print(json.dumps({"hookSpecificOutput":{"additionalContext":"card"}}))`,
  )
  writeFileSync(
    join(dir, "hooks", "session_context.py"),
    `import json;print(json.dumps({"allowed":${allowed ? "True" : "False"},"reason":"nope","text":"rules"}))`,
  )
  return dir
}

function fakeHandle(ready: Promise<void> = Promise.resolve(), version = 2) {
  const checks: [string, (i: any) => Promise<void>][] = []
  const marks = new Set<string>()
  const handle = {
    version,
    whenReady: () => ready,
    isAgentPrompt: (id: string) => marks.has(id),
    asAgentPrompt: async <T>(id: string, send: () => Promise<T>) => {
      marks.add(id)
      try {
        return await send()
      } finally {
        marks.delete(id)
      }
    },
    registerSessionCheck: (name: string, directory: string, check: (i: any) => Promise<void>) =>
      checks.push([`${name}@${directory}`, check]),
  }
  return { handle, checks, marks }
}

function fakeCtx(failOn: string[] = []) {
  const registered: Record<string, ((i: any) => any)[]> = {}
  const ctx = {
    location: { directory: tmp },
    session: {
      get: async () => ({}),
      hook: async (n: string, cb: any) => {
        if (failOn.includes(n)) throw new Error(`cannot register ${n}`)
        ;(registered[n] ??= []).push(cb)
      },
    },
    tool: { register: async () => {} },
  }
  return { ctx: ctx as any, registered }
}

const quiet = () => spyOn(console, "error").mockImplementation(() => {})

// --[ 1. the gate link ]-------------------------------------------------------

test("entry_is_the_retinue_plugin", () => {
  expect(entry.id).toBe("retinue")
  expect(typeof entry.setup).toBe("function")
})
test("without the gate's handle the plugin refuses to load", async () => {
  await expect(linkGate({})).rejects.toThrow("the gate plugin is not loaded")
  const { ctx } = fakeCtx()
  await expect(setupRetinue(ctx, fakeEngine(), () => linkGate({}))).rejects.toThrow("not loaded")
})
test("another handle version is refused", async () => {
  const { handle } = fakeHandle(Promise.resolve(), 1)
  await expect(linkGate({ [HANDLE_KEY]: handle })).rejects.toThrow("version 1")
})
test("a failed gate setup is refused", async () => {
  const failed = Promise.reject(new Error("tool hook"))
  failed.catch(() => {})
  const { handle } = fakeHandle(failed)
  await expect(linkGate({ [HANDLE_KEY]: handle })).rejects.toThrow("the gate plugin failed to load: tool hook")
})
test("linking binds the agent-prompt marks to the gate's", async () => {
  const { handle, marks } = fakeHandle()
  await linkGate({ [HANDLE_KEY]: handle })
  await asAgentPrompt("s9", async () => {
    expect(marks.has("s9")).toBe(true)
    expect(isAgentPrompt("s9")).toBe(true)
  })
  expect(isAgentPrompt("s9")).toBe(false)
})

// A boxed session's shell inherits the variable that turns the box on.
delete process.env[`${PLUGIN.toUpperCase()}_SESSION_BOX`]

// --[ 2. setup ]---------------------------------------------------------------

test("the session check goes to the gate under the plugin's name and folder", async () => {
  const { handle, checks } = fakeHandle()
  const { ctx } = fakeCtx()
  await setupRetinue(ctx, fakeEngine(false), async () => handle as any)
  // Under this plugin's name and its own folder.
  expect(checks.map(([n]) => n)).toEqual([`retinue@${tmp}`])
  const input = { sessionID: "s1", model: { providerID: "p", id: "m" }, system: [] as unknown[] }
  await expect(checks[0][1](input)).rejects.toThrow("Session refused: nope")
  expect(input.system).toEqual([])
})
test("an allowed session gets the rules, then the persona card", async () => {
  const { handle, checks } = fakeHandle()
  const { ctx, registered } = fakeCtx()
  await setupRetinue(ctx, fakeEngine(true), async () => handle as any)
  const input = { sessionID: "s1", model: { providerID: "p", id: "m" }, system: [] as unknown[] }
  await checks[0][1](input)
  for (const hook of registered.context) await hook(input)
  expect(input.system).toEqual([
    { type: "text", text: "rules" },
    { type: "text", text: "card" },
  ])
})
test("a hook that cannot register is reported, not thrown", async () => {
  const err = quiet()
  try {
    const { handle, checks } = fakeHandle()
    const { ctx } = fakeCtx(["context", "prompt"])
    await setupRetinue(ctx, fakeEngine(), async () => handle as any)
    // The session check is the gate's to run, so it is still in place.
    expect(checks.length).toBe(1)
  } finally {
    err.mockRestore()
  }
})
