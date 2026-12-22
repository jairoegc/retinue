// ----------------------------------------------------------------------------
//  FILE     unknown_tools.test.ts
//  PURPOSE  Tests for D8: an unrecognised tool is gated, not passed.
//  PART OF  retinue (opencode): the engine's test of the gate it runs with
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     The real external-writes guard runs under a temp HOME holding a
//           minimal instance (same shape as tests/gate/conftest.py).
//           Delegation is the RETINUE_DELEGATED variable, set per test.
// ----------------------------------------------------------------------------

import { expect, test } from "bun:test"
import { spawnSync } from "node:child_process"
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { ENGINE, GATE, gate, product } from "./live_gate"

const { BUILTIN_TOOLS, checkToolCall, runGuard, toClaudeShape } = gate
const { TOOLS, tool } = product
type ClaudeEvent = { hook_event_name: "PreToolUse"; tool_name: string; tool_input: Record<string, unknown>; cwd: string }
const WRITES_GUARD = join(GATE, "gate", "guard_external_writes.py")

// --[ 1. mapping ]-------------------------------------------------------------

test("builtin_table_lists_the_eleven_opencode_tools_and_our_own", () => {
  expect([...BUILTIN_TOOLS].sort()).toEqual(
    [
      "edit", "glob", "grep", "question", "read", "retinue_await",
      "retinue_close", "retinue_inbox", "retinue_knowledge", "retinue_message",
      "retinue_spawn", "retinue_task", "shell", "skill", "subagent", "webfetch",
      "websearch", "write",
    ].sort(),
  )
})
test("the summon tool is judged by name, never as an unknown tool", () => {
  // Unknown tools are gated as external writes; a summon is not one, and a
  // prompt asking for approval to summon would be noise the operator can't fix.
  expect(toClaudeShape("retinue_spawn", { agent: "x" }, []).tool_name).toBe(
    "retinue_spawn",
  )
})
test("the mailbox tools are judged by name, never as unknown tools", () => {
  for (const name of ["retinue_message", "retinue_inbox", "retinue_await"]) {
    expect(toClaudeShape(name, { to: "x" }, ["retinue"]).tool_name).toBe(name)
  }
})
test("every tool this plugin registers is judged by name", () => {
  // A plugin tool missing from BUILTIN_TOOLS is gated as an unknown external
  // write, so every call to it is blocked: retinue_task and retinue_knowledge
  // shipped that way. Scan the sources for exported tool("...") names.
  const names = new Set<string>()
  // Retinue's tools live in the engine's own plugin (gate-standalone D4).
  const dir = import.meta.dir
  for (const file of readdirSync(dir)) {
    if (!file.endsWith(".ts") || file.endsWith(".test.ts")) continue
    const text = readFileSync(join(dir, file), "utf8")
    for (const m of text.matchAll(/export const \w+ = tool\("([a-z_]+)"\)/g)) names.add(tool(m[1]))
  }
  expect(names.size).toBeGreaterThanOrEqual(7)
  expect([...names].sort()).toEqual(TOOLS.map(tool).sort())
  for (const name of names) {
    expect(BUILTIN_TOOLS.has(name)).toBe(true)
    expect(toClaudeShape(name, { action: "search" }, ["retinue"]).tool_name).toBe(name)
  }
})
test("builtin_without_claude_name_passes_through_unchanged", () => {
  for (const tool of ["glob", "grep", "question", "skill", "subagent", "websearch"]) {
    expect(toClaudeShape(tool, { a: 1 }, ["probe"])).toEqual({ tool_name: tool, tool_input: { a: 1 } })
  }
})
test("builtin_wins_over_a_server_with_a_matching_prefix", () => {
  expect(toClaudeShape("read", { path: "/a" }, ["read"]).tool_name).toBe("Read")
})
test("configured_server_tool_still_maps_to_its_server", () => {
  expect(toClaudeShape("probe_echo", {}, ["probe"]).tool_name).toBe("mcp__probe__echo")
})
test("unknown_name_maps_to_mcp_unknown", () => {
  for (const tool of ["execute", "somethingelse"]) {
    expect(toClaudeShape(tool, { code: "x" }, ["probe"])).toEqual({
      tool_name: `mcp__unknown__${tool}`,
      tool_input: { code: "x" },
    })
  }
})
test("mcp_tool_of_unlisted_server_maps_to_mcp_unknown", () => {
  expect(toClaudeShape("probe_echo", {}, []).tool_name).toBe("mcp__unknown__probe_echo")
})
test("already_claude_style_mcp_name_is_kept", () => {
  expect(toClaudeShape("mcp__srv__do", {}).tool_name).toBe("mcp__srv__do")
})

// --[ 2. real external-writes guard ]------------------------------------------

// Temp HOME with a neutral instance and the pointer the guard resolves.
function homeWithInstance(): string {
  const home = mkdtempSync(join(tmpdir(), "unknown-test-"))
  const inst = join(home, "repo/agents/chief")
  mkdirSync(join(inst, "shared-context"), { recursive: true })
  writeFileSync(
    join(inst, "instance.json"),
    JSON.stringify({
      operator: { name: "Operator", timezone: "UTC" },
      orgs: {},
      orchestrator: { id: "chief@personal", display: "Chief", session_prefix: "chief" },
      unit_prefix: "retinue-job",
      services: {
        gate: { agent: "warden@personal", settings: "~/s.json", delegated_env: "RETINUE_DELEGATED" },
        swarm: { agent: "swarm@personal", budget_command: ["true"] },
      },
    }),
  )
  const agent = (role: string, persona: string) => ({ role, home: join(home, persona), persona })
  writeFileSync(
    join(inst, "roster.json"),
    JSON.stringify({
      agents: {
        "chief@personal": agent("orchestrator", "Chief"),
        "swarm@personal": agent("swarm", "Swarm"),
        "warden@personal": agent("gate", "Warden"),
      },
      state_files: {},
    }),
  )
  mkdirSync(join(home, ".config/retinue"), { recursive: true })
  symlinkSync(inst, join(home, ".config/retinue/instance"))
  writeGatePolicy(home)
  return home
}

// The guards read the gate policy, not the instance: write it from the temp
// instance as the engine does (bin/gate_policy.py, HOME pointed at the temp).
function writeGatePolicy(home: string): void {
  const done = spawnSync("python3", [join(ENGINE, "bin", "gate_policy.py"), "write"], {
    env: { ...process.env, HOME: home, RETINUE_GATE_DIR: GATE },
    encoding: "utf8",
  })
  if (done.status !== 0) throw new Error(`gate_policy.py write failed: ${done.stderr}`)
}

async function withEnv(env: Record<string, string | undefined>, body: () => Promise<void>) {
  const saved = Object.fromEntries(Object.keys(env).map((k) => [k, process.env[k]]))
  for (const [k, v] of Object.entries(env)) v === undefined ? delete process.env[k] : (process.env[k] = v)
  try {
    await body()
  } finally {
    for (const [k, v] of Object.entries(saved)) v === undefined ? delete process.env[k] : (process.env[k] = v)
  }
}

test("delegated_run_blocks_code_mode_execute_through_real_guard", async () => {
  const home = homeWithInstance()
  await withEnv({ HOME: home, RETINUE_DELEGATED: "1" }, async () => {
    await expect(
      checkToolCall({ engineDir: GATE, cwd: home }, { tool: "execute", input: { code: "1" } }),
    ).rejects.toThrow("delegated runs never write externally")
  })
})
test("delegated_run_blocks_mcp_tool_of_unlisted_server", async () => {
  const home = homeWithInstance()
  await withEnv({ HOME: home, RETINUE_DELEGATED: "1" }, async () => {
    await expect(
      checkToolCall({ engineDir: GATE, cwd: home }, { tool: "probe_echo", input: {} }),
    ).rejects.toThrow("delegated runs never write externally")
  })
})
test("delegated_run_still_allows_builtin_read_and_glob", async () => {
  const home = homeWithInstance()
  await withEnv({ HOME: home, RETINUE_DELEGATED: "1" }, async () => {
    await checkToolCall({ engineDir: GATE, cwd: home }, { tool: "read", input: { path: join(home, "n.txt") } })
    await checkToolCall({ engineDir: GATE, cwd: home }, { tool: "glob", input: { pattern: "*" } })
  })
})
test("operator_run_gets_a_draft_id_for_unknown_tool", async () => {
  const home = homeWithInstance()
  await withEnv({ HOME: home, RETINUE_DELEGATED: undefined }, async () => {
    await expect(
      checkToolCall({ engineDir: GATE, cwd: home }, { tool: "execute", input: { code: "1" } }),
    ).rejects.toThrow("draft id")
  })
})
test("without_a_policy_unknown_tool_is_denied_fail_safe", async () => {
  const bare = mkdtempSync(join(tmpdir(), "unknown-bare-"))
  const event: ClaudeEvent = { hook_event_name: "PreToolUse", tool_name: "mcp__unknown__execute", tool_input: {}, cwd: bare }
  await withEnv({ HOME: bare, RETINUE_DELEGATED: undefined }, async () => {
    await expect(runGuard("python3", WRITES_GUARD, event, 5000)).rejects.toThrow("no gate policy")
  })
})
