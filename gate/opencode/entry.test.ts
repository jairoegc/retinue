// ----------------------------------------------------------------------------
//  FILE     entry.test.ts
//  PURPOSE  Tests for D2: nothing machine-specific in the plugin setup.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     Fake engine dirs hold stub guards; HOME is a temp dir because the
//           real guards read approvals and grants under Path.home().
// ----------------------------------------------------------------------------

import { expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import entry from "./entry"
import { GUARD_SCRIPTS, mcpServerNames, serverNamesOf, setupGate } from "./gate"

const tmp = mkdtempSync(join(tmpdir(), "entry-test-"))
process.env.HOME = tmp

// Built at runtime so this file never spells the protected folder name.
const SECRET_PATH = "/home/user/." + "secrets/token"

// A context whose tool.hook captures the callback so tests can fire it.
function fakeCtx(extra: Record<string, unknown> = {}) {
  const captured: { name?: string; cb?: (i: any) => Promise<void> | void } = {}
  const ctx = {
    location: { directory: tmp },
    tool: {
      hook: async (name: string, cb: any) => {
        // execute.after is registered too; the tests fire the before hook.
        if (name !== "execute.before") return
        captured.name = name
        captured.cb = cb
      },
    },
    session: { get: async () => ({}), hook: async () => {} },
    ...extra,
  }
  return { ctx: ctx as any, captured }
}

// Engine dir whose first guard denies with the cwd it was sent as reason.
function fakeEngineEchoingCwd(): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "gate"))
  GUARD_SCRIPTS.forEach((name, idx) => {
    const body =
      idx === 0
        ? `import json,sys;e=json.load(sys.stdin);print(json.dumps({"hookSpecificOutput":{"permissionDecision":"deny","permissionDecisionReason":"cwd="+e["cwd"]+" tool="+e["tool_name"]}}))`
        : "pass"
    writeFileSync(join(dir, "gate", name), body)
  })
  return dir
}

// --[ 1. engine dir from file location ]---------------------------------------

test("entry_source_has_no_literal_engine_path", () => {
  const src = readFileSync(join(import.meta.dir, "entry.ts"), "utf8")
  expect(src).not.toMatch(/\/home|\/tmp|\/Users/)
})
test("entry_plugin_has_id_and_reaches_real_engine_guards", async () => {
  expect(entry.id).toBe("retinue-gate")
  const { ctx, captured } = fakeCtx({ mcp: { list: async () => ({ data: [] }) } })
  await entry.setup(ctx)
  expect(captured.name).toBe("execute.before")
  await expect(captured.cb!({ tool: "read", input: { path: SECRET_PATH } })).rejects.toThrow("secrets")
})

// --[ 2. cwd from the session directory ]--------------------------------------

test("guards_receive_session_directory_not_process_cwd", async () => {
  const sessionDir = join(tmp, "session-dir")
  const { ctx, captured } = fakeCtx({ location: { directory: sessionDir }, mcp: { list: async () => ({ data: [] }) } })
  await setupGate(ctx, fakeEngineEchoingCwd())
  expect(process.cwd()).not.toBe(sessionDir)
  await expect(captured.cb!({ tool: "shell", input: { command: "ls" } })).rejects.toThrow(`cwd=${sessionDir}`)
})
test("setup_throws_when_tool_hook_registration_fails", async () => {
  const { ctx } = fakeCtx({ tool: { hook: async () => { throw new Error("no hook") } } })
  await expect(setupGate(ctx, fakeEngineEchoingCwd())).rejects.toThrow("no hook")
})

// --[ 3. MCP server names ]----------------------------------------------------

test("mcp_names_union_the_context_list_and_the_repo_file", async () => {
  const dir = mkdtempSync(join(tmp, "repo-"))
  const { ctx } = fakeCtx({
    location: { directory: dir },
    mcp: { list: async () => ({ data: [{ name: "alpha" }, { name: "beta" }] }) },
  })
  writeFileSync(join(dir, "opencode.json"), JSON.stringify({ mcp: { fromfile: {} } }))
  expect(await mcpServerNames(ctx)).toEqual(["alpha", "beta", "fromfile"])
})
test("mcp_names_read_the_v2_servers_block", async () => {
  const dir = mkdtempSync(join(tmp, "repo-"))
  writeFileSync(
    join(dir, "opencode.json"),
    JSON.stringify({ mcp: { servers: { atlassian: { type: "remote", url: "https://x" } } } }),
  )
  const { ctx } = fakeCtx({ location: { directory: dir } })
  expect(await mcpServerNames(ctx)).toEqual(["atlassian"])
})
test("mcp_names_read_the_per_run_config_named_in_the_environment", async () => {
  const dir = mkdtempSync(join(tmp, "repo-"))
  const runConfig = join(tmp, "run-abc.json")
  writeFileSync(
    runConfig,
    JSON.stringify({ mcp: { servers: { atlassian: { type: "remote" }, off: { type: "remote", disabled: true } } } }),
  )
  process.env.OPENCODE_CONFIG = runConfig
  try {
    const { ctx } = fakeCtx({ location: { directory: dir } })
    expect(await mcpServerNames(ctx)).toEqual(["atlassian"])
  } finally {
    delete process.env.OPENCODE_CONFIG
  }
})
test("mcp_names_skip_a_disabled_server_in_either_shape", () => {
  expect(serverNamesOf({ mcp: { servers: { a: {}, b: { disabled: true } } } })).toEqual(["a"])
  expect(serverNamesOf({ mcp: { a: {}, b: { disabled: true } } })).toEqual(["a"])
})
test("mcp_names_are_empty_for_a_config_with_no_mcp", () => {
  expect(serverNamesOf({ provider: {} })).toEqual([])
  expect(serverNamesOf(null)).toEqual([])
})
test("mcp_names_fall_back_to_repo_opencode_json_when_context_has_no_mcp", async () => {
  const dir = mkdtempSync(join(tmp, "repo-"))
  writeFileSync(join(dir, "opencode.json"), JSON.stringify({ mcp: { one: {}, two: {} } }))
  const { ctx } = fakeCtx({ location: { directory: dir } })
  expect(await mcpServerNames(ctx)).toEqual(["one", "two"])
})
test("mcp_names_fall_back_to_repo_file_when_context_list_throws", async () => {
  const dir = mkdtempSync(join(tmp, "repo-"))
  writeFileSync(join(dir, "opencode.json"), JSON.stringify({ mcp: { one: {} } }))
  const { ctx } = fakeCtx({
    location: { directory: dir },
    mcp: { list: async () => { throw new Error("not ready") } },
  })
  expect(await mcpServerNames(ctx)).toEqual(["one"])
})
test("mcp_names_empty_when_no_source_has_any", async () => {
  const dir = mkdtempSync(join(tmp, "repo-"))
  const { ctx } = fakeCtx({ location: { directory: dir } })
  expect(await mcpServerNames(ctx)).toEqual([])
})
test("setup_maps_mcp_tool_names_using_discovered_servers", async () => {
  const { ctx, captured } = fakeCtx({ mcp: { list: async () => ({ data: [{ name: "probe" }] }) } })
  await setupGate(ctx, fakeEngineEchoingCwd())
  await expect(captured.cb!({ tool: "probe_echo", input: {} })).rejects.toThrow("tool=mcp__probe__echo")
})

test("setup_registers_execute_after_and_a_failed_registration_throws", async () => {
  const names: string[] = []
  const { ctx } = fakeCtx()
  ctx.tool.hook = async (name: string) => {
    names.push(name)
  }
  await setupGate(ctx, fakeEngineEchoingCwd())
  expect(names).toEqual(["execute.before", "execute.after"])

  const { ctx: failing } = fakeCtx()
  failing.tool.hook = async (name: string) => {
    if (name === "execute.after") throw new Error("no after hook")
  }
  await expect(setupGate(failing, fakeEngineEchoingCwd())).rejects.toThrow("no after hook")
})
