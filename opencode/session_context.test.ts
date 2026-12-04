// ----------------------------------------------------------------------------
//  FILE     session_context.test.ts
//  PURPOSE  Tests for session_context.ts: text pushed, refusal thrown, cached.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-11
// ----------------------------------------------------------------------------
//  READ     session_context.py is replaced by fake scripts in a temp engine
//           dir. A fake script appends a line to runs.log so tests count
//           spawns. NOT RUN when written: bun is not installed on that host.
// ----------------------------------------------------------------------------

import { expect, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { sessionContextHook, sessionVerdict } from "./session_context"

const tmp = mkdtempSync(join(tmpdir(), "session-context-test-"))

// Engine dir whose session_context.py is `body`; every run logs to runs.log.
function engineWith(body: string): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "hooks"))
  const logPath = join(dir, "runs.log")
  writeFileSync(join(dir, "hooks", "session_context.py"), `open(${JSON.stringify(logPath)},"a").write("run\\n")\n${body}`)
  return dir
}
const runs = (dir: string) => (existsSync(join(dir, "runs.log")) ? readFileSync(join(dir, "runs.log"), "utf8").split("\n").length - 1 : 0)

const ALLOWED = `import json;print(json.dumps({"allowed":True,"reason":"","text":"the rules"}))`
const ALLOWED_EMPTY = `import json;print(json.dumps({"allowed":True,"reason":"","text":""}))`
const REFUSED = `import json;print(json.dumps({"allowed":False,"reason":"provider not approved","text":""}))`
const ECHO = `import json,sys;e=json.load(sys.stdin);print(json.dumps({"allowed":True,"reason":"","text":e["cwd"]+"|"+e["model"]["providerID"]+"|"+e["model"]["id"]}))`
const MODEL = { providerID: "deepseek", id: "chat" }
const input = (sessionID = "s1", model = MODEL) => ({ sessionID, model, system: [] as unknown[] })

// --[ 1. sessionVerdict ]------------------------------------------------------

test("verdict_sends_cwd_and_model_to_the_script", async () => {
  const v = await sessionVerdict(engineWith(ECHO), "/some/dir", MODEL)
  expect(v.text).toBe("/some/dir|deepseek|chat")
})
for (const [label, body] of [
  ["empty_output", "pass"],
  ["exit_one", "import sys;sys.exit(1)"],
  ["bad_json", `print("not json")`],
  ["wrong_shape", `print('{"allowed":"yes"}')`],
] as const) {
  test(`verdict_rejects_on_${label}`, async () => {
    await expect(sessionVerdict(engineWith(body), tmp, MODEL)).rejects.toThrow()
  })
}
test("verdict_rejects_on_timeout", async () => {
  await expect(sessionVerdict(engineWith("import time;time.sleep(5)"), tmp, MODEL, 200)).rejects.toThrow("timed out")
})

// --[ 2. context hook ]--------------------------------------------------------

test("allowed_session_gets_the_rules_text_in_the_system_prompt", async () => {
  const i = input()
  await sessionContextHook(engineWith(ALLOWED), tmp)(i)
  expect(i.system).toEqual([{ type: "text", text: "the rules" }])
})
test("allowed_session_with_empty_text_pushes_nothing", async () => {
  const i = input()
  await sessionContextHook(engineWith(ALLOWED_EMPTY), tmp)(i)
  expect(i.system).toEqual([])
})
test("refused_session_throws_with_the_reason_and_pushes_nothing", async () => {
  const i = input()
  await expect(sessionContextHook(engineWith(REFUSED), tmp)(i)).rejects.toThrow("Session refused: provider not approved")
  expect(i.system).toEqual([])
})
test("script_crash_throws_fail_closed", async () => {
  const i = input()
  await expect(sessionContextHook(engineWith("import sys;sys.exit(2)"), tmp)(i)).rejects.toThrow()
  expect(i.system).toEqual([])
})
test("script_runs_once_per_session_and_model", async () => {
  const engine = engineWith(ALLOWED)
  const hook = sessionContextHook(engine, tmp)
  await hook(input("s1"))
  await hook(input("s1"))
  expect(runs(engine)).toBe(1)
  await hook(input("s2"))
  expect(runs(engine)).toBe(2)
  await hook(input("s1", { providerID: "claude-agent", id: "sonnet" }))
  expect(runs(engine)).toBe(3)
})
test("refusal_stays_cached_and_keeps_refusing", async () => {
  const engine = engineWith(REFUSED)
  const hook = sessionContextHook(engine, tmp)
  await expect(hook(input())).rejects.toThrow("Session refused")
  await expect(hook(input())).rejects.toThrow("Session refused")
  expect(runs(engine)).toBe(1)
})


// --[ identity ]--------------------------------------------------------------

function identityEngine(gateBody: string): string {
  const dir = engineWith(gateBody)
  mkdirSync(join(dir, "bin"), { recursive: true })
  const logPath = join(dir, "identity.log")
  writeFileSync(
    join(dir, "bin", "session_identity.py"),
    `import sys\nopen(${JSON.stringify(logPath)},"a").write(" ".join(sys.argv[1:])+"\\n")\n`,
  )
  return dir
}

const identityRuns = (dir: string) =>
  existsSync(join(dir, "identity.log")) ? readFileSync(join(dir, "identity.log"), "utf8").trim().split("\n").length : 0

test("an allowed call records the model once per session", async () => {
  const dir = identityEngine(ALLOWED_EMPTY)
  expect(existsSync(join(dir, "bin", "session_identity.py"))).toBe(true)
  const hook = sessionContextHook(dir, "/x")
  await hook(input("s1"))
  await hook(input("s1"))
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(identityRuns(dir)).toBe(1)
})

test("a refused call records nothing", async () => {
  const dir = identityEngine(REFUSED)
  const hook = sessionContextHook(dir, "/x")
  await expect(hook(input("s1"))).rejects.toThrow(/refused/)
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(identityRuns(dir)).toBe(0)
})

test("a model switch records the new model", async () => {
  const dir = identityEngine(ALLOWED_EMPTY)
  expect(existsSync(join(dir, "bin", "session_identity.py"))).toBe(true)
  const hook = sessionContextHook(dir, "/x")
  await hook(input("s1"))
  await hook(input("s1", { providerID: "deepseek", id: "other" }))
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(identityRuns(dir)).toBe(2)
})

test("a failing recorder never fails the model call", async () => {
  const dir = engineWith(ALLOWED_EMPTY) // no bin/session_identity.py at all
  const hook = sessionContextHook(dir, "/x")
  await hook(input("s1"))
  expect(true).toBe(true)
})
