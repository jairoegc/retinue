// ----------------------------------------------------------------------------
//  FILE     cover.test.ts
//  PURPOSE  Task 3.1: a passed execute payload covers the nested calls it names
//           (design D3). Real engine guards, under a temp HOME.
//  PART OF  retinue (opencode): the engine's test of the gate it runs with
// ----------------------------------------------------------------------------
//  READ     Each test gets its own HOME with an instance pointer, so the
//           delegated-run marker is read from there, as in a real install.
//           Covers are in memory, so a test that ends a payload clears it.
// ----------------------------------------------------------------------------

import { afterEach, beforeEach, expect, test } from "bun:test"
import { spawnSync } from "node:child_process"
import { mkdirSync, mkdtempSync, unlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { ENGINE, GATE, gate } from "./live_gate"

const { answersTo, checkToolCall, delegatedRun, endCover, recordCover } = gate
type ExecuteInput = { tool: string; input: unknown; sessionID?: string; messageID?: string; id?: string }
type GateConfig = { engineDir: string; cwd?: string }
const savedHome = process.env.HOME
const savedMark = process.env.RETINUE_DELEGATED
let home = ""
let instanceJson = ""
let agentHome = ""

beforeEach(() => {
  home = mkdtempSync(join(tmpdir(), "cover-home-"))
  process.env.HOME = home
  delete process.env.RETINUE_DELEGATED
  const inst = join(home, ".config", "retinue", "instance")
  mkdirSync(join(inst, "shared-context"), { recursive: true })
  instanceJson = join(inst, "instance.json")
  writeInstance("RETINUE_DELEGATED")
  // The gated agent's own home: write-grants only enforces for a non-orchestrator
  // writer, and the writer is the agent whose home holds the working directory.
  agentHome = join(home, "agents", "warden")
  mkdirSync(agentHome, { recursive: true })
  writeFileSync(
    join(inst, "roster.json"),
    JSON.stringify({
      agents: {
        "chief@personal": { role: "orchestrator", home: inst, persona: "Chief" },
        "warden@personal": { role: "gate", home: agentHome, persona: "Warden" },
        "swarm@personal": { role: "swarm", home: inst },
      },
    }),
  )
  writeGatePolicy(home)
  // A fresh session per test: covers are in memory and would leak otherwise.
  session = `ses_${++seq}`
})

// The guards read the gate policy, not the instance: write it from the temp
// instance as the engine does (bin/gate_policy.py, HOME pointed at the temp).
function writeGatePolicy(home: string): void {
  const done = spawnSync("python3", [join(ENGINE, "bin", "gate_policy.py"), "write"], {
    env: { ...process.env, HOME: home, RETINUE_GATE_DIR: GATE },
    encoding: "utf8",
  })
  if (done.status !== 0) throw new Error(`gate_policy.py write failed: ${done.stderr}`)
}

let seq = 0
let session = ""

// A neutral instance, as tests/gate/conftest.py writes one.
function writeInstance(delegatedEnv: string): void {
  writeFileSync(
    instanceJson,
    JSON.stringify({
      operator: { name: "Operator", timezone: "UTC" },
      orgs: {},
      orchestrator: { id: "chief@personal", display: "Chief", session_prefix: "chief" },
      unit_prefix: "retinue-job",
      services: {
        gate: { agent: "warden@personal", settings: "~/x.json", delegated_env: delegatedEnv },
        swarm: { agent: "swarm@personal", budget_command: ["true"] },
      },
    }),
  )
}

afterEach(() => {
  if (savedHome === undefined) delete process.env.HOME
  else process.env.HOME = savedHome
  if (savedMark === undefined) delete process.env.RETINUE_DELEGATED
  else process.env.RETINUE_DELEGATED = savedMark
})

const cfg = (): GateConfig => ({ engineDir: GATE, cwd: agentHome })

const payload = (code: string, id = "call_1", messageID = "msg_1"): ExecuteInput => ({
  tool: "execute",
  input: { code },
  sessionID: session,
  messageID,
  id,
})
const nested = (tool: string, input: unknown, id = "call_2", messageID = "msg_1"): ExecuteInput => ({
  tool,
  input,
  sessionID: session,
  messageID,
  id,
})

const RENAME = 'return await tools.opencode.session_rename({ title: "x" })'
const SUMMON = 'return await tools.retinue_spawn({ agent: "x", title: "y" })'

test("an allowed payload's nested rename runs with no second draft id", async () => {
  await checkToolCall(cfg(), payload(RENAME))
  await checkToolCall(cfg(), nested("session_rename", { title: "x" }))
})

// Live 2.2.7 sends a nested call as `opencode_session_rename`: namespace,
// underscore, name. The three forms of one roster tool all answer to it.
test("the three forms of the roster tool answer to it", () => {
  for (const id of ["opencode.session_rename", "opencode_session_rename", "session_rename"]) {
    expect(answersTo(id, "opencode.session_rename")).toBe(true)
  }
  // A top-level tool is its own name, and only that.
  expect(answersTo("retinue_spawn", "retinue_spawn")).toBe(true)
  expect(answersTo("retinue.spawn", "retinue_spawn")).toBe(false)
})

test("an id that only resembles the roster tool does not answer to it", () => {
  for (const id of [
    "opencode_session_rename_extra",
    "other_session_rename",
    "opencode_session",
    "opencode_session_renamex",
    "opencode__session_rename",
    "opencode.session.rename",
  ]) {
    expect(answersTo(id, "opencode.session_rename")).toBe(false)
  }
})

test("a nested call under the live underscored id runs with no second draft id", async () => {
  await checkToolCall(cfg(), payload(RENAME))
  await checkToolCall(cfg(), nested("opencode_session_rename", { title: "x" }))
})

test("a nested id that only resembles the named one asks on its own", async () => {
  for (const [index, id] of ["opencode_session_rename_extra", "other_session_rename"].entries()) {
    await checkToolCall(cfg(), payload(RENAME))
    await expect(
      checkToolCall(cfg(), nested(id, { title: "x" }, `call_near_${index}`)),
    ).rejects.toThrow("external write blocked")
  }
})

test("a second identical nested rename is judged on its own", async () => {
  await checkToolCall(cfg(), payload(RENAME))
  await checkToolCall(cfg(), nested("session_rename", { title: "x" }, "call_2"))
  await expect(checkToolCall(cfg(), nested("session_rename", { title: "x" }, "call_3"))).rejects.toThrow(
    "external write blocked",
  )
})

test("an unnamed nested call asks with its own draft id", async () => {
  await checkToolCall(cfg(), payload(SUMMON))
  await expect(checkToolCall(cfg(), nested("session_rename", { title: "x" }))).rejects.toThrow(
    "external write blocked",
  )
})

test("a nested call after execute.after asks", async () => {
  await checkToolCall(cfg(), payload(RENAME, "call_1"))
  endCover(payload(RENAME, "call_1"))
  await expect(checkToolCall(cfg(), nested("session_rename", { title: "x" }))).rejects.toThrow(
    "external write blocked",
  )
})

test("a nested call under another message gets no cover", async () => {
  await checkToolCall(cfg(), payload(RENAME, "call_1", "msg_1"))
  await expect(
    checkToolCall(cfg(), nested("session_rename", { title: "x" }, "call_2", "msg_other")),
  ).rejects.toThrow("external write blocked")
})

test("a delegated run gets no cover", async () => {
  process.env.RETINUE_DELEGATED = "1"
  await checkToolCall(cfg(), payload(RENAME))
  await expect(checkToolCall(cfg(), nested("session_rename", { title: "x" }))).rejects.toThrow()
})

test("a cover names the calls its payload read: a nested write outside the grants is still blocked", async () => {
  recordCover(payload("", "call_w"), ["write"])
  const outside = "/etc/retinue-cover-probe-" + Date.now()
  let message = ""
  try {
    await checkToolCall(cfg(), nested("write", { path: outside, content: "x" }, "call_w2"))
  } catch (err) {
    message = (err as Error).message
  }
  // Blocked by the write-grants guard, not skipped with the external one.
  expect(message).toContain("outside warden@personal's home")
  expect(message).not.toContain("external write blocked")
})

test("an approved payload's nested call runs once on one approval, then asks again", async () => {
  // The payload names a shell call, so it asks: its draft id is the one to approve.
  const outer = payload('await tools.shell({ command: "git push origin dev" })', "call_p")
  let asked = ""
  try {
    await checkToolCall(cfg(), outer)
  } catch (err) {
    asked = /draft id ([0-9a-f]{12})/.exec((err as Error).message)?.[1] ?? ""
  }
  expect(asked).toMatch(/^[0-9a-f]{12}$/)
  // The operator's `approve <id>`: a timestamp marker, as record_approval.py writes.
  const approvals = join(home, ".local", "state", "retinue", "approvals")
  mkdirSync(approvals, { recursive: true })
  writeFileSync(join(approvals, asked), String(Date.now() / 1000))

  await checkToolCall(cfg(), outer) // the identical retry runs on that approval
  await checkToolCall(cfg(), nested("shell", { command: "git push origin dev" }, "call_n1"))
  await expect(
    checkToolCall(cfg(), nested("shell", { command: "git push origin dev" }, "call_n2")),
  ).rejects.toThrow("external write blocked")
})

test("the delegated marker name comes from the policy", async () => {
  writeInstance("OTHER_MARK")
  writeGatePolicy(home)
  process.env.OTHER_MARK = "1"
  expect(delegatedRun()).toBe(true)
  delete process.env.OTHER_MARK
  expect(delegatedRun()).toBe(false)
})

test("without a readable policy a run counts as delegated", () => {
  unlinkSync(join(home, ".config", "retinue-gate", "gate.json"))
  expect(delegatedRun()).toBe(true)
})

test("an instance alone no longer names the marker", () => {
  // The instance changed after the policy was written: the policy wins.
  writeInstance("OTHER_MARK")
  process.env.OTHER_MARK = "1"
  expect(delegatedRun()).toBe(false)
  delete process.env.OTHER_MARK
})
