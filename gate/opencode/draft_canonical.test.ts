// ----------------------------------------------------------------------------
//  FILE     draft_canonical.test.ts
//  PURPOSE  Task 4.2: an execute payload's draft id through checkToolCall.
//  PART OF  retinue (gate/opencode)
// ----------------------------------------------------------------------------
//  READ     The external-writes guard here is a stub that calls the REAL
//           engine draft_id (gate/common.py), so the id is the one the gate
//           would print. Everything else is faked to allow.
// ----------------------------------------------------------------------------

import { expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { checkToolCall, type ExecuteInput, type GateConfig } from "./gate"

const ENGINE = resolve(import.meta.dir, "../..")
const tmp = mkdtempSync(join(tmpdir(), "draft-canonical-"))

const STUB_EXTERNAL = `
import json, sys
sys.path.insert(0, ${JSON.stringify(join(ENGINE, "gate"))})
import common
e = json.load(sys.stdin)
i = common.draft_id(e["tool_name"], e["tool_input"])
print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny",
  "permissionDecisionReason": "external write blocked, draft id " + i}}))
`

function engineWithRealDraftId(): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "gate"))
  for (const name of ["guard_secrets.py", "guard_state_owners.py", "guard_write_grants.py"]) {
    writeFileSync(join(dir, "gate", name), "pass\n")
  }
  writeFileSync(join(dir, "gate", "guard_external_writes.py"), STUB_EXTERNAL)
  return dir
}

const config: GateConfig = { engineDir: engineWithRealDraftId(), cwd: tmp }

// The draft id a payload is asked under, or the failure if it did not ask.
async function draftFor(call: ExecuteInput): Promise<string> {
  try {
    await checkToolCall(config, call)
  } catch (err) {
    const match = /draft id ([0-9a-f]{12})/.exec((err as Error).message)
    if (match) return match[1]
    throw err
  }
  throw new Error("payload was allowed; expected a draft id")
}

const wrapper = (over: Partial<ExecuteInput> = {}): ExecuteInput => ({
  tool: "execute",
  input: { code: 'await tools.shell({ command: "ls" })' },
  sessionID: "ses_a",
  messageID: "msg_a",
  id: "call_a",
  ...over,
})

test("the same payload under other wrapper ids gets one draft id", async () => {
  const first = await draftFor(wrapper())
  const second = await draftFor(wrapper({ id: "call_b", messageID: "msg_b", sessionID: "ses_b" }))
  expect(second).toBe(first)
})

test("a payload with edge whitespace and no CR gets the id of its trimmed form", async () => {
  const base = await draftFor(wrapper())
  const padded = await draftFor(
    wrapper({ input: { code: '  \nawait tools.shell({ command: "ls" })\n\n' } }),
  )
  expect(padded).toBe(base)
})

test("a CRLF payload keeps its own id, distinct from its LF twin (CRLF not merged yet)", async () => {
  const lf = await draftFor(wrapper({ input: { code: 'await tools.shell({ command: "ls" })\nreturn 1' } }))
  const crlf = await draftFor(wrapper({ input: { code: 'await tools.shell({ command: "ls" })\r\nreturn 1' } }))
  expect(crlf).not.toBe(lf)
  const crlfElsewhere = await draftFor(
    wrapper({ id: "call_z", messageID: "msg_z", input: { code: 'await tools.shell({ command: "ls" })\r\nreturn 1' } }),
  )
  expect(crlfElsewhere).toBe(crlf)
})

test("payloads that differ in a command or a title get different ids", async () => {
  const ls = await draftFor(wrapper())
  const rm = await draftFor(wrapper({ input: { code: 'await tools.shell({ command: "rm -rf ~" })' } }))
  expect(rm).not.toBe(ls)
  const titleA = await draftFor(wrapper({ input: { code: 'await tools.other.session_rename({ title: "one" })' } }))
  const titleB = await draftFor(wrapper({ input: { code: 'await tools.other.session_rename({ title: "two" })' } }))
  expect(titleB).not.toBe(titleA)
})
