// ----------------------------------------------------------------------------
//  FILE     gate.test.ts
//  PURPOSE  Tests for gate.ts: mapping, failure modes, real guard wiring.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     Every spawned guard runs under a temp HOME: the engine reads
//           approvals and grants under Path.home(). Payloads are synthetic.
// ----------------------------------------------------------------------------

import { expect, test } from "bun:test"
import { mkdtempSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { checkToolCall, gatePlugin, isRootSession, runGuard, toClaudeShape, type ClaudeEvent } from "./gate"

// gate/opencode/ lives inside the engine: two levels up is the engine root.
const ENGINE = resolve(import.meta.dir, "../..")
const tmp = mkdtempSync(join(tmpdir(), "gate-test-"))
process.env.HOME = tmp // inherited by every spawned guard

// Built at runtime so this file never spells the protected folder name.
const SECRET_PATH = "/home/user/." + "secrets/token"

const EVENT: ClaudeEvent = { hook_event_name: "PreToolUse", tool_name: "Bash", tool_input: {}, cwd: tmp }

function fakeGuard(name: string, body: string): string {
  const path = join(tmp, name)
  writeFileSync(path, body)
  return path
}
const run = (script: string, timeoutMs = 5000) => runGuard("python3", script, EVENT, timeoutMs)

// --[ 1. mapping ]-------------------------------------------------------------

test("maps_shell_command_to_bash_shape", () => {
  expect(toClaudeShape("shell", { command: "ls" })).toEqual({ tool_name: "Bash", tool_input: { command: "ls" } })
})
test("maps_edit_path_to_edit_file_path", () => {
  expect(toClaudeShape("edit", { path: "/a", oldString: "x", newString: "y" })).toEqual({
    tool_name: "Edit",
    tool_input: { file_path: "/a", oldString: "x", newString: "y" },
  })
})
test("maps_write_path_to_write_file_path", () => {
  expect(toClaudeShape("write", { path: "/a", content: "c" })).toEqual({
    tool_name: "Write",
    tool_input: { file_path: "/a", content: "c" },
  })
})
test("maps_read_path_to_read_file_path", () => {
  expect(toClaudeShape("read", { path: "/a" })).toEqual({ tool_name: "Read", tool_input: { file_path: "/a" } })
})
test("maps_webfetch_url_to_webfetch_shape", () => {
  expect(toClaudeShape("webfetch", { url: "https://x.test" })).toEqual({
    tool_name: "WebFetch",
    tool_input: { url: "https://x.test" },
  })
})
test("maps_configured_mcp_server_tool_to_guard_shape", () => {
  expect(toClaudeShape("probe_echo", { text: "t" }, ["probe"])).toEqual({
    tool_name: "mcp__probe__echo",
    tool_input: { text: "t" },
  })
})
test("unconfigured_prefix_maps_to_mcp_unknown", () => {
  expect(toClaudeShape("other_thing", { a: 1 }, ["probe"])).toEqual({
    tool_name: "mcp__unknown__other_thing",
    tool_input: { a: 1 },
  })
})
test("prefers_longest_configured_server_when_names_overlap", () => {
  expect(toClaudeShape("probe_x_do", {}, ["probe", "probe_x"]).tool_name).toBe("mcp__probe_x__do")
})
test("keeps_mcp_tool_name_and_args_unchanged", () => {
  expect(toClaudeShape("mcp__srv__do", { a: 1 })).toEqual({ tool_name: "mcp__srv__do", tool_input: { a: 1 } })
})
test("passes_unknown_tool_through_with_original_name_and_args", () => {
  expect(toClaudeShape("subagent", { agent: "a", prompt: "p" })).toEqual({
    tool_name: "subagent",
    tool_input: { agent: "a", prompt: "p" },
  })
})

// --[ 2. decisions and failure modes ]------------------------------------------

test("allow_decision_returns_without_throwing", async () => {
  const allow = fakeGuard(
    "allow.py",
    `import json;print(json.dumps({"hookSpecificOutput":{"permissionDecision":"allow"}}))`,
  )
  await run(allow)
})
test("empty_stdout_exit_zero_is_allow_like_the_engine", async () => {
  await run(fakeGuard("silent.py", "pass"))
})
test("deny_decision_throws_with_guard_reason", async () => {
  const deny = fakeGuard(
    "deny.py",
    `import json;print(json.dumps({"hookSpecificOutput":{"permissionDecision":"deny","permissionDecisionReason":"no way, synthetic"}}))`,
  )
  await expect(run(deny)).rejects.toThrow("no way, synthetic")
})
test("spawn_error_throws", async () => {
  await expect(runGuard("/nonexistent/python3", "x.py", EVENT, 5000)).rejects.toThrow("could not start")
})
test("timeout_throws", async () => {
  await expect(run(fakeGuard("sleep.py", "import time;time.sleep(5)"), 100)).rejects.toThrow("timed out")
})
test("bad_output_throws", async () => {
  await expect(run(fakeGuard("bad.py", `print("not json")`))).rejects.toThrow("unparsable")
})
test("json_without_decision_throws", async () => {
  await expect(run(fakeGuard("nodec.py", `print("{}")`))).rejects.toThrow("no permissionDecision")
})
test("non_zero_exit_throws", async () => {
  await expect(run(fakeGuard("boom.py", "import sys;sys.exit(3)"))).rejects.toThrow("exited 3")
})

// --[ 3. real engine guards ]---------------------------------------------------

test("real_secrets_guard_denies_protected_store_read", async () => {
  const cfg = { engineDir: ENGINE, cwd: tmp }
  await expect(checkToolCall(cfg, { tool: "read", input: { path: SECRET_PATH } })).rejects.toThrow(
    "secrets",
  )
})
test("real_guards_allow_harmless_read", async () => {
  await checkToolCall({ engineDir: ENGINE, cwd: tmp }, { tool: "read", input: { path: join(tmp, "notes.txt") } })
})
test("configured_mcp_call_reaches_external_writes_guard_and_is_denied", async () => {
  const cfg = { engineDir: ENGINE, cwd: tmp, mcpServers: ["probe"] }
  await expect(checkToolCall(cfg, { tool: "probe_echo", input: { text: "t" } })).rejects.toThrow(
    "external write blocked",
  )
  // Same call without the server list is still gated, as mcp__unknown__ (D8).
  await expect(
    checkToolCall({ engineDir: ENGINE, cwd: tmp }, { tool: "probe_echo", input: { text: "t" } }),
  ).rejects.toThrow()
})
test("missing_engine_dir_blocks", async () => {
  await expect(
    checkToolCall({ engineDir: join(tmp, "nope"), cwd: tmp }, { tool: "shell", input: { command: "ls" } }),
  ).rejects.toThrow()
})

// --[ 4. plugin wiring ]--------------------------------------------------------

test("plugin_registers_execute_before_hook_that_throws_on_deny", async () => {
  let hookName = ""
  let cb: any
  const plugin = gatePlugin({ engineDir: ENGINE, cwd: tmp })
  plugin.setup({
    tool: {
      hook: (n, c) => {
        hookName = n
        cb = c
      },
    },
  })
  expect(hookName).toBe("execute.before")
  await expect(cb({ tool: "read", input: { path: SECRET_PATH } })).rejects.toThrow()
})

// --[ 5. approval provenance ]-------------------------------------------------

test("session_without_parent_is_root", async () => {
  expect(await isRootSession(async () => ({}), "s1")).toBe(true)
})
test("session_with_parent_is_not_root", async () => {
  expect(await isRootSession(async () => ({ parentID: "s0" }), "s1")).toBe(false)
})
test("unknown_session_is_not_root", async () => {
  expect(await isRootSession(async () => undefined, "s1")).toBe(false)
})
test("failed_lookup_is_not_root", async () => {
  expect(
    await isRootSession(async () => {
      throw new Error("boom")
    }, "s1"),
  ).toBe(false)
})
