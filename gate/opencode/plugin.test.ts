// ----------------------------------------------------------------------------
//  FILE     plugin.test.ts
//  PURPOSE  Tests for plugin.ts: the gate's hooks and its session gate.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     Fake engine dir: record_approval.py logs the session it saw to
//           approvals.log. HOME is a temp dir. Persona and session context
//           are the engine plugin's (opencode/plugin.test.ts).
// ----------------------------------------------------------------------------

import { expect, spyOn, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import entry from "./entry"
import { GUARD_SCRIPTS } from "./gate"
import { findHandle, publishHandle, sessionGateHook } from "./handle"
import { requiredSessionCheck } from "./gate"
import { setupPlugin } from "./plugin"

const tmp = mkdtempSync(join(tmpdir(), "plugin-test-"))
process.env.HOME = tmp

function fakeEngine(): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "gate"))
  mkdirSync(join(dir, "hooks"))
  for (const name of GUARD_SCRIPTS) writeFileSync(join(dir, "gate", name), "pass")
  writeFileSync(
    join(dir, "gate", "record_approval.py"),
    `import json,sys;e=json.load(sys.stdin);open(${JSON.stringify(join(dir, "approvals.log"))},"a").write(e["session_id"]+":"+e["prompt"]+"\\n")`,
  )
  writeFileSync(
    join(dir, "hooks", "persona.py"),
    `import json;print(json.dumps({"hookSpecificOutput":{"additionalContext":"card"}}))`,
  )
  return dir
}
const approvals = (dir: string) =>
  existsSync(join(dir, "approvals.log")) ? readFileSync(join(dir, "approvals.log"), "utf8").trim().split("\n") : []

type Registered = Record<string, (i: any) => Promise<void> | void>
// failOn: hook names whose registration rejects. `sessions` feeds session.get.
function fakeCtx(opts: { failOn?: string[]; sessions?: Record<string, { parentID?: string }> } = {}) {
  const registered: Registered = {}
  const awaited: string[] = []
  const register = (name: string) => async (_n: string, cb: any) => {
    await Promise.resolve()
    if (opts.failOn?.includes(name)) throw new Error(`cannot register ${name}`)
    registered[name] = cb
    awaited.push(name)
  }
  const ctx = {
    location: { directory: tmp },
    tool: { hook: (n: string, cb: any) => register("tool")(n, cb) },
    session: {
      get: async ({ sessionID }: { sessionID: string }) => opts.sessions?.[sessionID],
      hook: (n: string, cb: any) => register(n)(n, cb),
    },
  }
  return { ctx: ctx as any, registered, awaited }
}

// --[ 1. registration ]--------------------------------------------------------

test("entry_default_export_is_the_single_retinue_gate_plugin", () => {
  expect(entry.id).toBe("retinue-gate")
  expect(typeof entry.setup).toBe("function")
})
test("all_hooks_are_registered_and_awaited_before_setup_resolves", async () => {
  const { ctx, awaited } = fakeCtx()
  await setupPlugin(ctx, fakeEngine(), publishHandle({}).handle)
  // tool: execute.before and execute.after (task 3.2); context: the session gate.
  expect([...awaited].sort()).toEqual(["context", "prompt", "tool", "tool"])
})
test("failed_tool_hook_registration_throws_out_of_setup", async () => {
  const { ctx } = fakeCtx({ failOn: ["tool"] })
  await expect(setupPlugin(ctx, fakeEngine())).rejects.toThrow("cannot register tool")
})
test("failed_prompt_hook_registration_throws_out_of_setup", async () => {
  const { ctx } = fakeCtx({ failOn: ["prompt"] })
  await expect(setupPlugin(ctx, fakeEngine())).rejects.toThrow("cannot register prompt")
})
test("failed_context_registration_throws_out_of_setup", async () => {
  const { ctx } = fakeCtx({ failOn: ["context"] })
  await expect(setupPlugin(ctx, fakeEngine())).rejects.toThrow("cannot register context")
})

// --[ 2. hook behaviour ]------------------------------------------------------

test("prompt_hook_records_approval_for_root_session_only", async () => {
  const engine = fakeEngine()
  const { ctx, registered } = fakeCtx({ sessions: { root: {}, child: { parentID: "root" } } })
  await setupPlugin(ctx, engine)
  await registered.prompt({ sessionID: "child", prompt: { text: "approve abc" } })
  expect(approvals(engine)).toEqual([])
  await registered.prompt({ sessionID: "root", prompt: { text: "approve abc" } })
  expect(approvals(engine)).toEqual(["root:approve abc"])
})
test("prompt_hook_ignores_unknown_session_fail_closed", async () => {
  const engine = fakeEngine()
  const { ctx, registered } = fakeCtx()
  await setupPlugin(ctx, engine)
  await registered.prompt({ sessionID: "ghost", prompt: { text: "approve abc" } })
  expect(approvals(engine)).toEqual([])
})
// --[ 3. session gate ]--------------------------------------------------------

function policyNaming(check: string | null): void {
  const dir = join(tmp, ".config", "retinue-gate")
  mkdirSync(dir, { recursive: true })
  const doc: Record<string, unknown> = { version: 1 }
  if (check !== null) doc.session_check = check
  writeFileSync(join(dir, "gate.json"), JSON.stringify(doc))
}

async function gateHook() {
  const { ctx, registered } = fakeCtx()
  const { handle } = publishHandle({})
  await setupPlugin(ctx, fakeEngine(), handle)
  return { handle, hook: registered.context }
}

test("a policy naming a session check refuses sessions until it registers", async () => {
  policyNaming("retinue")
  const { handle, hook } = await gateHook()
  await expect(hook({ sessionID: "s1" })).rejects.toThrow("the retinue plugin is not loaded")
  handle.registerSessionCheck("retinue", tmp, async (i) => {
    i.system.push("rules")
  })
  const input = { sessionID: "s1", system: [] as unknown[] }
  await hook(input)
  expect(input.system).toEqual(["rules"])
})
test("a registered check that throws refuses the session", async () => {
  policyNaming("retinue")
  const { handle, hook } = await gateHook()
  handle.registerSessionCheck("retinue", tmp, async () => {
    throw new Error("Session refused: nope")
  })
  await expect(hook({ sessionID: "s1" })).rejects.toThrow("Session refused: nope")
})
test("without a policy a registered check still runs", async () => {
  rmSync(join(tmp, ".config", "retinue-gate"), { recursive: true, force: true })
  const { handle, hook } = await gateHook()
  await hook({ sessionID: "s1" })
  handle.registerSessionCheck("retinue", tmp, async () => {
    throw new Error("Session refused: provider")
  })
  await expect(hook({ sessionID: "s1" })).rejects.toThrow("provider")
})
test("entry_publishes_a_handle_that_settles_with_setup", async () => {
  const found = findHandle()
  expect(found?.version).toBe(2)
  expect(typeof found?.registerSessionCheck).toBe("function")
})

test("a second module copy joins the handle, never replaces it", () => {
  const target = {}
  const first = publishHandle(target)
  const second = publishHandle(target)
  expect(second.handle).toBe(first.handle)
})
test("session checks never cross folders", async () => {
  policyNaming("retinue")
  const { handle } = publishHandle({})
  const seen: string[] = []
  handle.registerSessionCheck("retinue", "/a", async () => void seen.push("a"))
  handle.registerSessionCheck("retinue", "/b", async () => void seen.push("b"))
  await sessionGateHook(handle, "/b", requiredSessionCheck)({ sessionID: "s" })
  expect(seen).toEqual(["b"])
  await expect(sessionGateHook(handle, "/c", requiredSessionCheck)({ sessionID: "s" })).rejects.toThrow(
    "not loaded",
  )
})
test("ready waits for a setup, and one success outweighs an earlier failure", async () => {
  const target = {}
  const a = publishHandle(target)
  const b = publishHandle(target)
  const waiting = a.handle.whenReady()
  a.settle(new Error("tool hook"))
  await expect(waiting).rejects.toThrow("tool hook")
  b.settle()
  await a.handle.whenReady()
})
