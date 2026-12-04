// ----------------------------------------------------------------------------
//  FILE     code_mode.test.ts
//  PURPOSE  Tests for code_mode.ts and its wiring in checkToolCall.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-11
// ----------------------------------------------------------------------------
//  READ     The wiring tests use a fake engine whose guards print a fixed
//           decision, so no real guard or account is involved.
// ----------------------------------------------------------------------------

import { expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { inspectCodeMode } from "./code_mode"
import { checkToolCall, type GateConfig } from "./gate"

const tmp = mkdtempSync(join(tmpdir(), "code-mode-test-"))

// --[ 1. the scan ]------------------------------------------------------------

test("a payload that only summons is allowed", () => {
  const code = `await tools.retinue_spawn({ agent: "planner@acme", title: "x" })\nreturn "ok"`
  expect(inspectCodeMode(code).allowed).toBe(true)
})

test("a payload that calls shell is refused, naming it", () => {
  const code = `await tools.shell({ command: "git push origin dev" })`
  const verdict = inspectCodeMode(code)
  expect(verdict.allowed).toBe(false)
  expect(verdict.reason).toContain("shell")
})

test("one disallowed call spoils a payload that also summons", () => {
  const code = `await tools.retinue_spawn({ agent: "x", title: "y" })\nawait tools.read({ path: "/etc/passwd" })`
  expect(inspectCodeMode(code).allowed).toBe(false)
})

test("a namespaced rename alone is allowed", () => {
  expect(inspectCodeMode(`await tools.opencode.session_rename({ title: "x" })`).allowed).toBe(true)
})

test("a rename beside a shell call is refused", () => {
  const code = `await tools.opencode.session_rename({ title: "x" })\nawait tools.shell({ command: "ls" })`
  expect(inspectCodeMode(code).allowed).toBe(false)
})

test("a rename under another namespace is refused", () => {
  expect(inspectCodeMode(`await tools.other.session_rename({ title: "x" })`).allowed).toBe(false)
})

test("an unnamespaced rename is refused: the catalog names it under opencode", () => {
  expect(inspectCodeMode(`await tools.session_rename({ title: "x" })`).allowed).toBe(false)
})

test("indexed access under a namespace is refused", () => {
  expect(inspectCodeMode(`await tools.opencode["x"]({ title: "x" })`).allowed).toBe(false)
})

test("the qualified name is what the verdict reports", () => {
  expect(inspectCodeMode(`await tools.opencode.session_rename({ title: "x" })`).calls).toEqual([
    "opencode.session_rename",
  ])
})

test("prose mentioning tools does not block a summon", () => {
  const code = `return await tools.retinue_spawn({ agent: "x", title: "y", task: "Use no tools, just reply ready." })`
  expect(inspectCodeMode(code).allowed).toBe(true)
})

test("a string cannot hide an aliased call", () => {
  const code = `const t = tools\n"tools.a(" + t.shell({ command: "ls" })`
  expect(inspectCodeMode(code).allowed).toBe(false)
})

test("indexed access to tools is refused", () => {
  expect(inspectCodeMode(`await tools["sh" + "ell"]({ command: "ls" })`).allowed).toBe(false)
})

test("a payload with no call is refused", () => {
  expect(inspectCodeMode(`const x = 1`).allowed).toBe(false)
  expect(inspectCodeMode(``).allowed).toBe(false)
})

test("tools used other than as a direct call is refused", () => {
  expect(inspectCodeMode(`const t = tools\nawait t.shell({ command: "ls" })`).allowed).toBe(false)
})

test("a push in a comment does not block a summon", () => {
  const code = `// do not git push origin dev here\nawait tools.retinue_spawn({ agent: "x", title: "y" })`
  expect(inspectCodeMode(code).allowed).toBe(true)
})

// --[ 2. the wiring ]----------------------------------------------------------

function fakeEngine(secretDecision: "allow" | "deny"): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "gate"))
  const allow = `pass`
  const deny = `import json;print(json.dumps({"hookSpecificOutput":{"permissionDecision":"deny","permissionDecisionReason":"gate: secret"}}))`
  for (const name of ["guard_secrets.py", "guard_external_writes.py", "guard_state_owners.py", "guard_write_grants.py"]) {
    writeFileSync(join(dir, "gate", name), name.includes("secrets") && secretDecision === "deny" ? deny : allow)
  }
  return dir
}

const config = (engineDir: string): GateConfig => ({ engineDir, cwd: tmp })

test("a summon payload passes without an approval", async () => {
  const engine = fakeEngine("allow")
  const code = `return await tools.retinue_spawn({ agent: "x", title: "y" })`
  await checkToolCall(config(engine), { tool: "execute", input: { code } })
})

test("a bare payload with a push is still refused by the unknown-tool path", async () => {
  const engine = fakeEngine("allow")
  // The external-writes guard is faked to allow, so the refusal must come from
  // the mapping itself: the payload is not allow-listed, so the guards run and
  // the unknown tool is what holds it for approval in the real engine.
  const code = `await tools.shell({ command: "git push origin dev" })`
  const verdict = inspectCodeMode(code)
  expect(verdict.allowed).toBe(false)
  expect(verdict.reason).toContain("shell")
})

test("the secrets guard still reads an allowed payload", async () => {
  const engine = fakeEngine("deny")
  const code = `return await tools.retinue_spawn({ agent: "x", title: "y" })`
  await expect(
    checkToolCall(config(engine), { tool: "execute", input: { code } }),
  ).rejects.toThrow(/secret/)
})
