// ----------------------------------------------------------------------------
//  FILE     approval_channel.test.ts
//  PURPOSE  Tests for approval_channel.ts and its wiring in gate.ts/plugin.ts.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  READ     A fake permission API stands in for OpenCode's: `answer` decides
//           how each assert ends. The wiring tests use a fake engine whose
//           external-writes guard blocks with a draft id until
//           record_approval.py has written that draft's marker, and consumes it.
// ----------------------------------------------------------------------------

import { expect, test } from "bun:test"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import {
  approvalChannel,
  CARD_ACTION,
  cardLogger,
  cardText,
  draftOf,
  forceAsk,
  pendingReader,
  type CardAbout,
  type CardOutcome,
  type ChannelDeps,
  type EvaluateInput,
} from "./approval_channel"
import { withTypedFallback } from "./approval_channel"
import { checkToolCall, GUARD_SCRIPTS, recordCardApproval, type GateConfig } from "./gate"
import { setupCards } from "./plugin"

const tmp = mkdtempSync(join(tmpdir(), "cards-test-"))
process.env.HOME = tmp

const DRAFT = "abcdef012345"
const BLOCK = new Error(`Warden: external write blocked, draft id ${DRAFT}. Show the operator the full content.`)
const PUSH = { tool: "shell", input: { command: "git -C /r push origin dev" }, sessionID: "ses_root", messageID: "msg_1", id: "call_1" }

type Answer = "once" | "always" | "reject" | "never" | "unattended"

function fakePermission(answer: Answer | (() => Answer)) {
  const asserts: any[] = []
  const replies: any[] = []
  const hooks: Record<string, (p: EvaluateInput) => void> = {}
  const pendingIds: Array<{ id: string; action: string; resources: string[] }> = []
  const permission = {
    async assert(arg: any) {
      asserts.push(arg)
      const now = typeof answer === "function" ? answer() : answer
      if (now === "unattended") throw new Error(`Permission ${arg.action} needs approval, and nobody is present to give it`)
      if (now === "reject") throw new Error("The user rejected permission to use this specific tool call.")
      if (now === "never") {
        pendingIds.push({ id: `per_${asserts.length}`, action: arg.action, resources: arg.resources })
        return new Promise(() => {})
      }
      await new Promise((r) => setTimeout(r, 5))
    },
    async hook(name: string, cb: any) {
      hooks[name] = cb
    },
    async list() {
      return { data: pendingIds }
    },
    async reply(arg: any) {
      replies.push(arg)
    },
  }
  return { permission, asserts, replies, hooks }
}

function deps(permission: any, over: Partial<ChannelDeps> = {}) {
  const recorded: string[] = []
  const logged: Array<[string, CardOutcome]> = []
  const d: ChannelDeps = {
    permission,
    isRoot: async (id) => id === "ses_root",
    delegated: () => false,
    record: async (draft, session) => {
      recorded.push(`${session}:${draft}`)
    },
    log: (draft, outcome) => logged.push([draft, outcome]),
    ttlMs: 2000,
    ...over,
  }
  return { d, recorded, logged }
}

// --[ 1. the card ]------------------------------------------------------------

test("card_text_names_draft_tool_and_exact_call", () => {
  expect(cardText(DRAFT, PUSH)).toBe(`draft ${DRAFT}: shell: git -C /r push origin dev`)
  expect(cardText(DRAFT, { tool: "github_create_issue", input: { title: "x" } })).toBe(
    `draft ${DRAFT}: github_create_issue: {"title":"x"}`,
  )
  expect(draftOf(BLOCK.message)).toBe(DRAFT)
  expect(draftOf("Warden: delegated runs never write externally.")).toBeNull()
})

test("grant_records_the_approval_once_and_asks_with_the_card", async () => {
  const fake = fakePermission("once")
  const { d, recorded, logged } = deps(fake.permission)
  expect(await approvalChannel(d).offer(PUSH, BLOCK)).toBe(true)
  expect(recorded).toEqual([`ses_root:${DRAFT}`])
  expect(logged).toEqual([[DRAFT, "granted"]])
  expect(fake.asserts).toEqual([
    {
      sessionID: "ses_root",
      action: CARD_ACTION,
      resources: [`draft ${DRAFT}: shell: git -C /r push origin dev`],
      source: { type: "tool", messageID: "msg_1", id: "call_1" },
    },
  ])
  // No `save` list: an "always" answer stores no rule.
  expect("save" in fake.asserts[0]).toBe(false)
})

test("decline_and_cancel_refuse_and_record_nothing", async () => {
  const fake = fakePermission("reject")
  const { d, recorded, logged } = deps(fake.permission)
  await expect(approvalChannel(d).offer(PUSH, BLOCK)).rejects.toThrow(`Warden: the operator declined draft ${DRAFT}`)
  expect(recorded).toEqual([])
  expect(logged).toEqual([[DRAFT, "declined"]])
})

test("expiry_withdraws_the_card_and_says_retry_for_a_new_card", async () => {
  const fake = fakePermission("never")
  const { d, recorded, logged } = deps(fake.permission, { ttlMs: 30 })
  await expect(approvalChannel(d).offer(PUSH, BLOCK)).rejects.toThrow(`expired unanswered. Retry the identical call to raise a new card`)
  expect(recorded).toEqual([])
  expect(logged).toEqual([[DRAFT, "expired"]])
  expect(fake.replies).toEqual([{ sessionID: "ses_root", requestID: "per_1", decision: "reject", message: "expired" }])
})

test("forced_ask_overrides_an_always_rule_and_leaves_other_actions", () => {
  const card = { action: CARD_ACTION, effect: "allow" }
  forceAsk(card)
  expect(card.effect).toBe("ask")
  const denied = { action: CARD_ACTION, effect: "deny" }
  forceAsk(denied)
  expect(denied.effect).toBe("deny")
  const other = { action: "tool.use", effect: "allow" }
  forceAsk(other)
  expect(other.effect).toBe("allow")
})

test("an_identical_call_shares_the_pending_card_and_stays_blocked", async () => {
  let release: () => void = () => {}
  const fake = fakePermission("once")
  fake.permission.assert = async (arg: any) => {
    fake.asserts.push(arg)
    await new Promise<void>((r) => (release = r))
  }
  const { d, recorded, logged } = deps(fake.permission)
  const channel = approvalChannel(d)
  const first = channel.offer(PUSH, BLOCK)
  await new Promise((r) => setTimeout(r, 5))
  const second = channel.offer({ ...PUSH, id: "call_2" }, BLOCK)
  await new Promise((r) => setTimeout(r, 5))
  release()
  expect(await first).toBe(true)
  expect(await second).toBe(false)
  expect(fake.asserts.length).toBe(1)
  expect(recorded).toEqual([`ses_root:${DRAFT}`])
  expect(logged.map(([, o]) => o).sort()).toEqual(["granted", "shared"])
})

test("delegated_child_and_unattended_sessions_keep_the_block", async () => {
  const fake = fakePermission("once")
  expect(await approvalChannel(deps(fake.permission, { delegated: () => true }).d).offer(PUSH, BLOCK)).toBe(false)
  expect(await approvalChannel(deps(fake.permission).d).offer({ ...PUSH, sessionID: "ses_child" }, BLOCK)).toBe(false)
  expect(await approvalChannel(deps(fake.permission).d).offer({ ...PUSH, sessionID: undefined }, BLOCK)).toBe(false)
  expect(fake.asserts.length).toBe(0)
  const unattended = deps(fakePermission("unattended").permission)
  expect(await approvalChannel(unattended.d).offer(PUSH, BLOCK)).toBe(false)
  expect(unattended.logged).toEqual([[DRAFT, "unavailable"]])
})

test("a_block_without_a_draft_id_raises_no_card", async () => {
  const fake = fakePermission("once")
  const secrets = new Error("Warden: blocked, `command` touches a private key file.")
  expect(await approvalChannel(deps(fake.permission).d).offer(PUSH, secrets)).toBe(false)
  expect(fake.asserts.length).toBe(0)
})

test("the_log_writer_appends_json_lines", () => {
  const path = join(tmp, "state", "cards.jsonl")
  cardLogger(path)(DRAFT, "declined")
  const line = JSON.parse(readFileSync(path, "utf8").trim())
  expect(line.draft).toBe(DRAFT)
  expect(line.outcome).toBe("declined")
  cardLogger("")(DRAFT, "declined") // an unusable path loses the line, not the call
})

// --[ 2. wiring through checkToolCall ]----------------------------------------

function fakeEngine(): string {
  const dir = mkdtempSync(join(tmp, "engine-"))
  mkdirSync(join(dir, "gate"))
  for (const name of GUARD_SCRIPTS) writeFileSync(join(dir, "gate", name), "pass")
  const marker = join(dir, "marker")
  // Blocks with the draft id until the marker exists; consumes it (one use).
  writeFileSync(
    join(dir, "gate", "guard_external_writes.py"),
    `import json,os,sys
m=${JSON.stringify(marker)}
if os.path.exists(m):
    os.remove(m)
else:
    print(json.dumps({"hookSpecificOutput":{"permissionDecision":"deny","permissionDecisionReason":"Warden: external write blocked, draft id ${DRAFT}. They approve it on the approval card in their front-end."}}))
`,
  )
  writeFileSync(
    join(dir, "gate", "record_approval.py"),
    `import json,re,sys
e=json.load(sys.stdin)
if re.fullmatch(r"approve [0-9a-f]{12}", e["prompt"]): open(${JSON.stringify(marker)},"w").write(e["session_id"])
open(${JSON.stringify(join(dir, "prompts.log"))},"a").write(e["prompt"]+"\\n")
`,
  )
  return dir
}

function wired(answer: Answer) {
  const engineDir = fakeEngine()
  const config: GateConfig = { engineDir, cwd: tmp }
  const fake = fakePermission(answer)
  const { d, logged } = deps(fake.permission, {
    record: (draft, session) => recordCardApproval(config, draft, session),
  })
  config.cards = approvalChannel(d)
  return { config, engineDir, fake, logged }
}

test("approve_on_the_card_runs_the_call_once_then_a_retry_asks_again", async () => {
  const { config, engineDir, fake } = wired("once")
  await checkToolCall(config, PUSH) // granted: guards ran again and passed
  expect(readFileSync(join(engineDir, "prompts.log"), "utf8")).toBe(`approve ${DRAFT}\n`)
  expect(existsSync(join(engineDir, "marker"))).toBe(false) // consumed
  await checkToolCall(config, PUSH)
  expect(fake.asserts.length).toBe(2) // the retry raised its own card
})

test("decline_on_the_card_throws_and_runs_nothing", async () => {
  const { config, engineDir } = wired("reject")
  await expect(checkToolCall(config, PUSH)).rejects.toThrow("declined")
  expect(existsSync(join(engineDir, "prompts.log"))).toBe(false)
})

test("typed_approve_still_releases_with_cards_on", async () => {
  const { config, engineDir, fake } = wired("never")
  writeFileSync(join(engineDir, "marker"), "typed") // as record_approval.py on a typed line
  await checkToolCall(config, PUSH)
  expect(fake.asserts.length).toBe(0)
})

test("cards_off_is_todays_block", async () => {
  const engineDir = fakeEngine()
  await expect(checkToolCall({ engineDir, cwd: tmp }, PUSH)).rejects.toThrow(`draft id ${DRAFT}`)
  // the guard promised a card; with none possible the agent gets the typed form
  await expect(checkToolCall({ engineDir, cwd: tmp }, PUSH)).rejects.toThrow("No card can be shown in this session")
})

test("record_card_approval_takes_only_a_draft_id", async () => {
  const engineDir = fakeEngine()
  await expect(recordCardApproval({ engineDir }, "approve abc", "ses_root")).rejects.toThrow("not a draft id")
  expect(existsSync(join(engineDir, "prompts.log"))).toBe(false)
})

// --[ 3. setup: switch, fence, permission API ]--------------------------------

function statusEngine(status: object | null): string {
  const dir = fakeEngine()
  if (status !== null) {
    writeFileSync(join(dir, "gate", "approval_cards.py"), `print(${JSON.stringify(JSON.stringify(status))})`)
  }
  return dir
}

function setupCtx(permission: any) {
  return { location: { directory: tmp }, session: { get: async () => ({}) }, permission } as any
}

test("setup_turns_cards_on_only_with_switch_and_fence", async () => {
  const on = { on: true, switch: true, fence: true, ttl_seconds: 600, log: join(tmp, "c.jsonl") }
  const fake = fakePermission("once")
  const config: GateConfig = { engineDir: statusEngine(on) }
  await setupCards(setupCtx(fake.permission), config)
  expect(config.cards).toBeDefined()
  expect(Object.keys(fake.hooks)).toEqual(["evaluate"])

  for (const status of [{ on: false, switch: true, fence: false }, { on: false, switch: false, fence: true }, null]) {
    const off = fakePermission("once")
    const cfg: GateConfig = { engineDir: statusEngine(status) }
    await setupCards(setupCtx(off.permission), cfg)
    expect(cfg.cards).toBeUndefined()
    expect(Object.keys(off.hooks)).toEqual([])
  }
})

test("setup_without_a_permission_api_or_hook_keeps_cards_off", async () => {
  const on = { on: true, switch: true, fence: true }
  const none: GateConfig = { engineDir: statusEngine(on) }
  await setupCards(setupCtx(undefined), none)
  expect(none.cards).toBeUndefined()
  const fake = fakePermission("once")
  fake.permission.hook = async () => {
    throw new Error("no such hook")
  }
  const broken: GateConfig = { engineDir: statusEngine(on) }
  await setupCards(setupCtx(fake.permission), broken)
  expect(broken.cards).toBeUndefined()
})

const CARD_BLOCK = new Error(
  `Warden: external write blocked, draft id ${DRAFT}. Show the operator the full content; they approve it on the approval card in their front-end. Wait for it, then retry the identical call; never ask for a typed code.`,
)

test("expiry_names_the_typed_form_only_as_a_fallback", async () => {
  const fake = fakePermission("never")
  const { d } = deps(fake.permission, { ttlMs: 30 })
  await expect(approvalChannel(d).offer(PUSH, BLOCK)).rejects.toThrow(`do not relay a code`)
})

test("a_card_first_block_gets_the_typed_form_when_no_card_can_show", () => {
  const out = withTypedFallback(CARD_BLOCK)
  expect(out.message).toContain(CARD_BLOCK.message)
  expect(out.message).toContain(`No card can be shown in this session`)
  expect(out.message).toContain(`\`approve ${DRAFT}\``)
})

test("a_typed_form_block_is_left_alone", () => {
  expect(withTypedFallback(BLOCK)).toBe(BLOCK)
  const delegated = new Error("Warden: delegated runs never write externally. Return this call to Chief as a draft.")
  expect(withTypedFallback(delegated)).toBe(delegated)
})

// --[ card-log-type: what a card was for ]--------------------------------------

const MARKER = "zz-marker-7f3a"
const MARKED = { ...PUSH, input: { command: `git -C /r push origin ${MARKER}` } }

function pendingDir(record: object | null): string {
  const dir = mkdtempSync(join(tmp, "pending-"))
  if (record !== null) writeFileSync(join(dir, `${DRAFT}.json`), JSON.stringify(record))
  return dir
}

const RECORD = { cwd: "/home/x/repo/r", tool: "Bash", target: "git push", at: 1 }

function aboutLog(answer: Answer, record: object | null, ttlMs = 2000) {
  const fake = fakePermission(answer)
  const path = join(mkdtempSync(join(tmp, "log-")), "cards.jsonl")
  const write = cardLogger(path)
  const logged: Array<[string, CardOutcome, CardAbout | undefined]> = []
  const { d } = deps(fake.permission, {
    ttlMs,
    pending: pendingReader(pendingDir(record)),
    log: (draft, outcome, about) => {
      logged.push([draft, outcome, about])
      write(draft, outcome, about)
    },
  })
  return { channel: approvalChannel(d), logged, path }
}

const lines = (path: string) =>
  readFileSync(path, "utf8").trim().split("\n").map((l) => JSON.parse(l))

test("a_granted_card_logs_kind_tool_folder_and_session", async () => {
  const { channel, path } = aboutLog("once", RECORD)
  expect(await channel.offer(MARKED, BLOCK)).toBe(true)
  const [entry] = lines(path)
  expect(entry).toMatchObject({ draft: DRAFT, outcome: "granted", kind: "git push", tool: "Bash", folder: RECORD.cwd, session: "ses_root" })
  expect(Object.keys(entry).sort()).toEqual(["at", "draft", "folder", "kind", "outcome", "session", "tool"])
})

test("declined_and_expired_cards_log_the_kind_too", async () => {
  const declined = aboutLog("reject", RECORD)
  await expect(declined.channel.offer(MARKED, BLOCK)).rejects.toThrow("declined")
  expect(lines(declined.path)[0]).toMatchObject({ outcome: "declined", kind: "git push" })
  const expired = aboutLog("never", RECORD, 30)
  await expect(expired.channel.offer(MARKED, BLOCK)).rejects.toThrow("expired")
  expect(lines(expired.path)[0]).toMatchObject({ outcome: "expired", kind: "git push" })
})

test("a_missing_or_broken_record_logs_the_old_fields_and_still_approves", async () => {
  const missing = aboutLog("once", null)
  expect(await missing.channel.offer(MARKED, BLOCK)).toBe(true)
  expect(Object.keys(lines(missing.path)[0]).sort()).toEqual(["at", "draft", "outcome", "session"])
  const fake = fakePermission("once")
  const { d, recorded } = deps(fake.permission, {
    pending: () => {
      throw new Error("unreadable")
    },
  })
  expect(await approvalChannel(d).offer(MARKED, BLOCK)).toBe(true)
  expect(recorded).toEqual([`ses_root:${DRAFT}`])
})

test("the_log_never_holds_the_command", async () => {
  // A record carrying extra fields (or the command) adds only the named ones.
  const { channel, path } = aboutLog("once", { ...RECORD, command: MARKED.input.command, input: MARKER })
  expect(await channel.offer(MARKED, BLOCK)).toBe(true)
  expect(readFileSync(path, "utf8")).not.toContain(MARKER)
})

test("the_pending_reader_takes_only_a_draft_id", () => {
  const read = pendingReader(pendingDir(RECORD))
  expect(read(DRAFT)).toEqual({ kind: "git push", tool: "Bash", folder: RECORD.cwd })
  expect(read("../../etc/x")).toBeNull()
  expect(pendingReader("")(DRAFT)).toBeNull()
})
