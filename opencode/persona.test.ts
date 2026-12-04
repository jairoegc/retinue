// ----------------------------------------------------------------------------
//  FILE     persona.test.ts
//  PURPOSE  Tests for persona.ts: card appended, cached, fail-quiet (D4).
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     persona.py is replaced by fake scripts in a temp engine dir. A
//           fake script appends a line to runs.log so tests count spawns.
// ----------------------------------------------------------------------------

import { expect, spyOn, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { personaContextHook, personaText } from "./persona"

const tmp = mkdtempSync(join(tmpdir(), "persona-test-"))

// Engine dir whose persona.py is `body`; every run logs to <dir>/runs.log.
function engineWith(body: string): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "hooks"))
  const logPath = join(dir, "runs.log")
  writeFileSync(join(dir, "hooks", "persona.py"), `open(${JSON.stringify(logPath)},"a").write("run\\n")\n${body}`)
  return dir
}
const runs = (dir: string) => (existsSync(join(dir, "runs.log")) ? readFileSync(join(dir, "runs.log"), "utf8").split("\n").length - 1 : 0)

const CARD = `import json;print(json.dumps({"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"I am the card"}}))`
const ECHO_CWD = `import json,sys;e=json.load(sys.stdin);print(json.dumps({"hookSpecificOutput":{"additionalContext":e["hook_event_name"]+"@"+e["cwd"]}}))`

// Silence and capture the one-line stderr log.
function captureStderr() {
  const lines: string[] = []
  const spy = spyOn(console, "error").mockImplementation((...a: unknown[]) => void lines.push(a.join(" ")))
  return { lines, restore: () => spy.mockRestore() }
}

// --[ 1. personaText ]---------------------------------------------------------

test("persona_text_returns_additional_context", async () => {
  expect(await personaText(engineWith(CARD), tmp)).toBe("I am the card")
})
test("persona_text_sends_session_start_event_with_session_dir", async () => {
  expect(await personaText(engineWith(ECHO_CWD), "/some/dir")).toBe("SessionStart@/some/dir")
})
for (const [label, body] of [
  ["empty_output", "pass"],
  ["exit_one", "import sys;sys.exit(1)"],
  ["bad_json", `print("not json")`],
  ["no_additional_context", `print("{}")`],
  ["blank_additional_context", `print('{"hookSpecificOutput":{"additionalContext":"  "}}')`],
] as const) {
  test(`persona_text_is_null_and_logs_one_line_on_${label}`, async () => {
    const err = captureStderr()
    try {
      expect(await personaText(engineWith(body), tmp)).toBeNull()
      expect(err.lines.length).toBe(1)
    } finally {
      err.restore()
    }
  })
}
test("persona_text_is_null_on_timeout", async () => {
  const err = captureStderr()
  try {
    expect(await personaText(engineWith("import time;time.sleep(5)"), tmp, 100)).toBeNull()
    expect(err.lines.length).toBe(1)
  } finally {
    err.restore()
  }
})
test("persona_text_is_null_when_engine_dir_missing", async () => {
  const err = captureStderr()
  try {
    expect(await personaText(join(tmp, "nope"), tmp)).toBeNull()
  } finally {
    err.restore()
  }
})

// --[ 2. context hook ]--------------------------------------------------------

test("context_hook_appends_text_part_to_system_on_every_call", async () => {
  const hook = personaContextHook(engineWith(CARD), tmp)
  const input = { sessionID: "s1", system: [] as unknown[] }
  await hook(input)
  await hook(input)
  expect(input.system).toEqual([
    { type: "text", text: "I am the card" },
    { type: "text", text: "I am the card" },
  ])
})
test("context_hook_runs_persona_once_per_session", async () => {
  const dir = engineWith(CARD)
  const hook = personaContextHook(dir, tmp)
  await hook({ sessionID: "s1", system: [] })
  await hook({ sessionID: "s1", system: [] })
  expect(runs(dir)).toBe(1)
  await hook({ sessionID: "s2", system: [] })
  expect(runs(dir)).toBe(2)
})
test("context_hook_runs_concurrent_first_calls_once", async () => {
  const dir = engineWith(CARD)
  const hook = personaContextHook(dir, tmp)
  await Promise.all([hook({ sessionID: "s1", system: [] }), hook({ sessionID: "s1", system: [] })])
  expect(runs(dir)).toBe(1)
})
test("context_hook_caches_a_failure_and_leaves_system_untouched", async () => {
  const err = captureStderr()
  try {
    const dir = engineWith("import sys;sys.exit(1)")
    const hook = personaContextHook(dir, tmp)
    const input = { sessionID: "s1", system: [] as unknown[] }
    await hook(input)
    await hook(input)
    expect(input.system).toEqual([])
    expect(runs(dir)).toBe(1)
    expect(err.lines.length).toBe(1)
  } finally {
    err.restore()
  }
})
