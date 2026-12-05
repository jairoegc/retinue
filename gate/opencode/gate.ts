// ----------------------------------------------------------------------------
//  FILE     gate.ts
//  PURPOSE  Shim: OpenCode tool call -> engine gate guards, throw on deny.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-10
// ----------------------------------------------------------------------------
//  READ     No gate logic here (D1). The guards are the engine's Python
//           hooks; this maps the call to the Claude PreToolUse shape, pipes
//           it as JSON on stdin and reads the decision JSON on stdout.
//           Contract: retinue/gate/common.py run_guard() and deny().
//  GOTCHA   Fail closed (D2): spawn error, non-zero exit, timeout and
//           unparsable stdout all throw. Empty stdout + exit 0 is the
//           engine's "allow" (run_guard prints nothing when check is None).
//  GOTCHA   @opencode/plugin is not a dependency (design D6), so the plugin
//           types are declared structurally below. Keep them minimal.
//  CODE MODE An `execute` payload is read by code_mode.ts: its calls are
//           named `tools.name(` or `tools.namespace.name(`, and only
//           allow-listed names pass (opencode.session_rename, retinue_spawn,
//           retinue_close). An allowed payload is judged by the secrets guard.
//  COVER    A passed payload covers the nested calls it names (section 3c):
//           those calls skip the external-writes guard only. The cover lives in
//           memory, keyed by session and message id, and ends on execute.after
//           or the approval TTL. A delegated run gets none, and so does a run
//           whose instance cannot be read (fail closed).
//  DRAFT ID The external-writes guard's draft id is common.py draft_id. An
//           `execute` payload with no CR has its edge whitespace dropped before
//           hashing; a payload with a CR (CRLF) keeps its exact bytes, so its
//           id does not move. Nothing else is normalised, and wrapper ids
//           (call, message, session) never reach the hash. CRLF and LF twins are
//           not merged yet (a later change).
// ----------------------------------------------------------------------------

import { spawn } from "node:child_process"
import { withTypedFallback, type CardChannel } from "./approval_channel"
import { inspectCodeMode } from "./code_mode"
import { readFileSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"
import { env, tool, unit } from "./product"

// --[ 1. types and constants ]-------------------------------------------------

export const GUARD_TIMEOUT_MS = 10_000
export const GUARD_SCRIPTS = [
  "guard_secrets.py",
  "guard_external_writes.py",
  "guard_state_owners.py",
  "guard_write_grants.py",
] as const

export type GateConfig = {
  engineDir: string // retinue checkout; guards live in <engineDir>/gate/
  python?: string // default "python3"
  timeoutMs?: number // per guard
  cwd?: string // sent as event.cwd; default process.cwd()
  mcpServers?: string[] // MCP server names; default none (see toClaudeShape)
  cards?: CardChannel // approval cards (approval_channel.ts); absent = typed approve only
}

export type ClaudeEvent = {
  hook_event_name: "PreToolUse"
  tool_name: string
  tool_input: Record<string, unknown>
  cwd: string
  session_id?: string
}

export type ExecuteInput = {
  tool: string
  input: unknown
  sessionID?: string
  messageID?: string // OpenCode's wrapper fields: traced only, never hashed
  id?: string
}
export type PluginContext = {
  tool: {
    hook(
      name: "execute.before",
      cb: (i: ExecuteInput) => void | Promise<void>,
    ): Promise<unknown>
    hook(
      name: "execute.after",
      cb: (i: ExecuteInput) => void | Promise<void>,
    ): Promise<unknown>
  }
}

// --[ 2. OpenCode -> Claude mapping ]------------------------------------------
//
// One table owns tool names. The file tools rename `path` to `file_path`.
// A tool is judged in this order: Claude-mapped built-in, other built-in
// (name kept), configured MCP server's tool, already mcp__*, and anything
// else becomes mcp__unknown__<name> (D8): the external-writes guard then
// gates it (no read verb means approval; a delegated run is blocked). That
// covers an MCP server we could not list and Code Mode's `execute`.

const TOOL_NAMES: Record<string, string> = {
  shell: "Bash",
  edit: "Edit",
  write: "Write",
  read: "Read",
  webfetch: "WebFetch",
}
// OpenCode 2.2.5 built-ins: the ONLY list of names passed through. A new
// built-in in a later OpenCode is gated until added here (safe direction).
export const BUILTIN_TOOLS: ReadonlySet<string> = new Set([
  ...Object.keys(TOOL_NAMES),
  "glob",
  "grep",
  "question",
  "skill",
  "subagent",
  "websearch",
  // Registered by this plugin: known, so the guards judge it by name instead
  // of treating it as an unknown external write.
  tool("spawn"),
  tool("close"),
  // The agent mailbox and its tasks (mailbox.ts): no external write, judged
  // by name.
  tool("message"),
  tool("inbox"),
  tool("await"),
  tool("task"),
  // Knowledge (knowledge.ts): reads Markdown and writes drafts inside the
  // instance only.
  tool("knowledge"),
])
const PATH_TO_FILE_PATH = new Set(["edit", "write", "read"])

// OpenCode advertises an MCP tool as <server>_<tool>; the engine guard only
// knows mcp__<server>__<tool>. Splitting on `_` is ambiguous (both parts may
// contain `_`), so only the configured server names decide, longest first.
function toMcpName(tool: string, servers: string[]): string | null {
  const match = servers
    .filter((s) => tool.startsWith(`${s}_`) && tool.length > s.length + 1)
    .sort((a, b) => b.length - a.length)[0]
  return match === undefined ? null : `mcp__${match}__${tool.slice(match.length + 1)}`
}

function claudeNameFor(tool: string, servers: string[]): string {
  if (BUILTIN_TOOLS.has(tool)) return tool
  const mcp = toMcpName(tool, servers)
  if (mcp !== null) return mcp
  return tool.startsWith("mcp__") ? tool : `mcp__unknown__${tool}`
}

export function toClaudeShape(
  tool: string,
  input: unknown,
  mcpServers: string[] = [],
): { tool_name: string; tool_input: Record<string, unknown> } {
  const args = (input && typeof input === "object" ? input : {}) as Record<string, unknown>
  const tool_name = TOOL_NAMES[tool] ?? claudeNameFor(tool, mcpServers)
  if (!PATH_TO_FILE_PATH.has(tool) || !("path" in args)) {
    return { tool_name, tool_input: { ...args } }
  }
  const { path, ...rest } = args
  return { tool_name, tool_input: { file_path: path, ...rest } }
}

// --[ 3. run one guard, fail closed ]------------------------------------------
//
// Resolves on allow, throws Error(reason) on anything else.

export type Exit = { code: number | null; stdout: string; stderr: string; timedOut: boolean }

export function runProcess(cmd: string, args: string[], stdin: string, timeoutMs: number): Promise<Exit> {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, { stdio: ["pipe", "pipe", "pipe"] })
    let stdout = ""
    let stderr = ""
    let timedOut = false
    const timer = setTimeout(() => {
      timedOut = true
      child.kill("SIGKILL")
    }, timeoutMs)
    child.stdout.on("data", (d) => (stdout += d))
    child.stderr.on("data", (d) => (stderr += d))
    child.on("error", (err) => {
      clearTimeout(timer)
      reject(err)
    })
    child.on("close", (code) => {
      clearTimeout(timer)
      resolve({ code, stdout, stderr, timedOut })
    })
    // A guard that exits early closes stdin: ignore EPIPE, exit code tells.
    child.stdin.on("error", () => {})
    child.stdin.end(stdin)
  })
}

function parseDecision(stdout: string, script: string): string | null {
  if (stdout.trim() === "") return null
  let parsed: any
  try {
    parsed = JSON.parse(stdout)
  } catch {
    throw new Error(`gate: ${script} printed unparsable output, blocking`)
  }
  const out = parsed?.hookSpecificOutput
  if (!out || typeof out.permissionDecision !== "string") {
    throw new Error(`gate: ${script} printed no permissionDecision, blocking`)
  }
  if (out.permissionDecision === "allow") return null
  return String(out.permissionDecisionReason ?? `gate: ${script} denied`)
}

export async function runGuard(
  python: string,
  script: string,
  event: ClaudeEvent,
  timeoutMs: number,
): Promise<void> {
  let res: Exit
  try {
    res = await runProcess(python, [script], JSON.stringify(event), timeoutMs)
  } catch (err) {
    throw new Error(`gate: could not start ${script}: ${(err as Error).message}, blocking`)
  }
  if (res.timedOut) throw new Error(`gate: ${script} timed out after ${timeoutMs} ms, blocking`)
  if (res.code !== 0) {
    throw new Error(`gate: ${script} exited ${res.code}: ${res.stderr.trim().slice(0, 200)}, blocking`)
  }
  const reason = parseDecision(res.stdout, script)
  if (reason !== null) throw new Error(reason)
}

// --[ 3c. payload cover (design D3) ]------------------------------------------
//
// A passed execute payload covers the nested calls it names (task 3.1). The
// cover is held in memory only: never on disk, no input, nothing another
// agent can write. It is keyed by session and message id, which is the link
// design D1 prefers; without a shared message id no cover forms and the nested
// call is asked (fail closed). A cover ends on its execute.after or the
// approval TTL. A nested call uses up one named entry and skips the
// external-writes guard only: the secrets and write-grant guards still run.

export const COVER_TTL_MS = 10 * 60 * 1000
export const EXTERNAL_WRITES = "guard_external_writes.py"
const DEFAULT_DELEGATED_ENV = env("DELEGATED")

type Cover = { callID: string | undefined; names: string[]; expires: number }
const covers = new Map<string, Cover[]>()

function coverKey(i: ExecuteInput): string | null {
  return i.sessionID && i.messageID ? `${i.sessionID}\n${i.messageID}` : null
}

// Live covers for a key; expired or spent ones are dropped as they are seen.
function liveCovers(key: string, now: number): Cover[] {
  const live = (covers.get(key) ?? []).filter((c) => c.expires > now && c.names.length > 0)
  if (live.length > 0) covers.set(key, live)
  else covers.delete(key)
  return live
}

// A nested call's tool id is the catalog name with its namespace joined by an
// underscore (live 2.2.7: `opencode_session_rename`, never the bare name and
// never the dotted one). Accept exactly the three forms of the SAME roster
// tool: dotted (`opencode.session_rename`), underscored (`opencode_session_rename`)
// and, for a top-level tool, the bare name. Nothing else: a suffixed or
// other-namespace id is not this tool and does not answer to it.
export function answersTo(tool: string, qualified: string): boolean {
  if (tool === qualified) return true
  const dot = qualified.lastIndexOf(".")
  if (dot < 0) return false
  const namespace = qualified.slice(0, dot)
  const name = qualified.slice(dot + 1)
  return tool === `${namespace}_${name}` || tool === name
}

// The gate's policy (gate/policy.py: same path, same override variable).
// Only its JSON shape and version are checked here; staleness and the full
// schema are the Python guards' job, and they run on every tool call.
export const POLICY_ENV = env("GATE_POLICY")
export const POLICY_VERSION = 1

export function policyPath(): string {
  const override = process.env[POLICY_ENV]
  if (override) return override.startsWith("~/") ? join(process.env.HOME || homedir(), override.slice(2)) : override
  // HOME first, as the engine's Path.home() reads it; homedir() is the fallback.
  return join(process.env.HOME || homedir(), ".config", unit("gate"), "gate.json")
}

// The policy, or null when it is missing, unparsable or another version.
export function readPolicy(): Record<string, unknown> | null {
  try {
    const doc = JSON.parse(readFileSync(policyPath(), "utf8"))
    if (doc === null || typeof doc !== "object" || doc.version !== POLICY_VERSION) return null
    return doc
  } catch {
    return null
  }
}

// A run marked delegated gets no cover. The marker's name is the policy's
// `delegated_env`. Without a usable policy the run counts as delegated: no
// cover, fail closed.
export function delegatedRun(): boolean {
  const policy = readPolicy()
  if (policy === null) return true
  const configured = policy.delegated_env
  const name = typeof configured === "string" && configured !== "" ? configured : DEFAULT_DELEGATED_ENV
  return Boolean(process.env[name])
}

// The plugin whose session check must answer every session (handle.ts), or
// null. A missing or broken policy names none: the guards refuse its tool
// calls anyway, and registered checks still run.
export function requiredSessionCheck(): string | null {
  const named = readPolicy()?.session_check
  return typeof named === "string" && named !== "" ? named : null
}

// Record the calls a passed payload names. Nothing is recorded without a
// session and message id to key on, or for a payload that names no call.
export function recordCover(i: ExecuteInput, names: string[], now = Date.now()): void {
  const key = coverKey(i)
  if (key === null || names.length === 0) return
  const list = liveCovers(key, now)
  list.push({ callID: i.id, names: [...names], expires: now + COVER_TTL_MS })
  covers.set(key, list)
}

// execute.after: the payload's run is over, so its cover ends with it. An
// after without a call id ends every cover under its key (less cover, not more).
export function endCover(i: ExecuteInput): void {
  const key = coverKey(i)
  if (key === null) return
  if (i.id === undefined) {
    covers.delete(key)
    return
  }
  const list = (covers.get(key) ?? []).filter((c) => c.callID !== i.id)
  if (list.length > 0) covers.set(key, list)
  else covers.delete(key)
}

// True when a live cover names this nested call; that name is used up.
export function useCover(i: ExecuteInput, now = Date.now()): boolean {
  const key = coverKey(i)
  if (key === null) return false
  for (const cover of liveCovers(key, now)) {
    const at = cover.names.findIndex((name) => answersTo(i.tool, name))
    if (at >= 0) {
      cover.names.splice(at, 1)
      return true
    }
  }
  return false
}

// --[ 4. plugin ]--------------------------------------------------------------
//
// checkToolCall runs the guards in order; the first deny or failure throws.

// Code Mode sends every inner call inside one `execute` payload. An allow-listed
// payload is judged by its text; anything else keeps the old path, where an
// unknown tool asks the operator.
export function codeModePayload(i: ExecuteInput): string | null {
  if (i.tool !== "execute") return null
  const input = (i.input ?? {}) as Record<string, unknown>
  return typeof input.code === "string" ? input.code : null
}

export async function checkToolCall(config: GateConfig, i: ExecuteInput): Promise<void> {
  const code = codeModePayload(i)
  if (code !== null) {
    const verdict = inspectCodeMode(code)
    if (verdict.allowed) {
      // The secrets guard is the one that must still read the payload: a code
      // block can carry a credential in a string, even with no shell access.
      const secrets = GUARD_SCRIPTS.find((name) => name.includes("secrets"))
      if (secrets === undefined) throw new Error("gate: no secrets guard to run, blocking")
      const event: ClaudeEvent = {
        hook_event_name: "PreToolUse",
        tool_name: "Bash",
        tool_input: { command: code },
        cwd: config.cwd ?? process.cwd(),
        ...(i.sessionID ? { session_id: i.sessionID } : {}),
      }
      await runGuard(config.python ?? "python3", join(config.engineDir, "gate", secrets), event, config.timeoutMs ?? GUARD_TIMEOUT_MS)
      // The payload passed on its own calls: cover the calls it names.
      if (!delegatedRun()) recordCover(i, verdict.calls)
      return
    }
    // Fall through: the guards see an unknown tool and hold it for approval,
    // naming why in the reason the operator reads.
  }
  const { tool_name, tool_input } = toClaudeShape(i.tool, i.input, config.mcpServers)
  const event: ClaudeEvent = {
    hook_event_name: "PreToolUse",
    tool_name,
    tool_input,
    cwd: config.cwd ?? process.cwd(),
    ...(i.sessionID ? { session_id: i.sessionID } : {}),
  }
  // A nested call a passed payload named: its approval was the payload's, so
  // only the external-writes guard is skipped. The others still run.
  const covered = i.tool !== "execute" && useCover(i)
  const guards = async () => {
    for (const name of GUARD_SCRIPTS) {
      if (covered && name === EXTERNAL_WRITES) continue
      await runGuard(
        config.python ?? "python3",
        join(config.engineDir, "gate", name),
        event,
        config.timeoutMs ?? GUARD_TIMEOUT_MS,
      )
    }
  }
  try {
    await guards()
  } catch (err) {
    // A block with a draft id may be answered on a card; a grant records the
    // approval, and the guards run again to consume it. Anything else throws.
    if (!(err instanceof Error)) throw err
    if (config.cards === undefined) throw withTypedFallback(err)
    if (!(await config.cards.offer(i, err))) throw withTypedFallback(err)
    await guards()
  }
  // Every guard passed on a payload that was not allowed: that is an operator
  // approval of the payload, so its named calls are covered.
  if (code !== null) recordCover(i, inspectCodeMode(code).calls)
}

// Stand-in for `define` from @opencode/plugin (not installed): identity, as
// the real one only types the object.
const define = <T>(plugin: T): T => plugin

export function gatePlugin(config: GateConfig) {
  return define({
    id: unit("gate-shim"),
    // The real hook() returns Promise<Registration>: await it, or a failed
    // registration is silent and the gate is open.
    async setup(ctx: PluginContext) {
      await ctx.tool.hook("execute.before", (i) => checkToolCall(config, i))
      // Ends a payload's cover with its run (task 3.2). Awaited, so a failed
      // registration throws out of setup and the gate does not half-load.
      await ctx.tool.hook("execute.after", (i) => endCover(i))
    },
  })
}

// --[ 5. approval provenance (G4, D4) ]---------------------------------------
//
// Owns: deciding WHO may record `approve <id>`. Assumes: record_approval.py
// is the engine's hook and reads a Claude UserPromptSubmit event. Hands off:
// the marker (the engine writes it under Path.home()).
// OpenCode fires the `prompt` hook for a child session too (its task text is
// a user message), so the hook alone proves nothing. The only discriminator
// found is `parentID` on ctx.session.get(): absent on a root session, set on
// a child. Tool output and model text never reach the prompt hook.

export type SessionInfo = { parentID?: string } | null | undefined
export type SessionLookup = (sessionID: string) => Promise<SessionInfo>
export type PromptInput = { sessionID: string; prompt: { text?: string } }

// Fail closed: a lookup error or a missing session counts as "not root".
export async function isRootSession(lookup: SessionLookup, sessionID: string): Promise<boolean> {
  try {
    const session = await lookup(sessionID)
    return Boolean(session) && !session?.parentID
  } catch {
    return false
  }
}

export async function recordApprovalIfRoot(
  config: GateConfig,
  lookup: SessionLookup,
  i: PromptInput,
): Promise<boolean> {
  if (!(await isRootSession(lookup, i.sessionID))) return false
  const event = {
    hook_event_name: "UserPromptSubmit",
    prompt: i.prompt?.text ?? "",
    session_id: i.sessionID,
    cwd: config.cwd ?? process.cwd(),
  }
  const res = await runProcess(
    config.python ?? "python3",
    [join(config.engineDir, "gate", "record_approval.py")],
    JSON.stringify(event),
    config.timeoutMs ?? GUARD_TIMEOUT_MS,
  )
  if (res.timedOut || res.code !== 0) {
    throw new Error(`gate: record_approval.py failed (exit ${res.code}), no approval recorded`)
  }
  return true
}

// A granted card: the same script as a typed approve, with a prompt the
// plugin builds from the draft it raised (design D1), never model text.
export async function recordCardApproval(config: GateConfig, draft: string, sessionID: string): Promise<void> {
  if (!/^[0-9a-f]{12}$/.test(draft)) throw new Error("gate: not a draft id, no approval recorded")
  const event = {
    hook_event_name: "UserPromptSubmit",
    prompt: `approve ${draft}`,
    session_id: sessionID,
    cwd: config.cwd ?? process.cwd(),
  }
  const res = await runProcess(
    config.python ?? "python3",
    [join(config.engineDir, "gate", "record_approval.py")],
    JSON.stringify(event),
    config.timeoutMs ?? GUARD_TIMEOUT_MS,
  )
  if (res.timedOut || res.code !== 0) {
    throw new Error(`gate: record_approval.py failed (exit ${res.code}), no approval recorded`)
  }
}

// The cards' switch and fence, from gate/approval_cards.py (design D5). Any
// failure reads as off: the block with a draft id applies, as before.
export type CardStatus = { on: boolean; fence?: boolean; switch?: boolean; ttl_seconds?: number; log?: string; pending?: string }

export async function cardStatus(config: GateConfig): Promise<CardStatus> {
  try {
    const res = await runProcess(
      config.python ?? "python3",
      [join(config.engineDir, "gate", "approval_cards.py"), "status"],
      "",
      config.timeoutMs ?? GUARD_TIMEOUT_MS,
    )
    if (res.timedOut || res.code !== 0) return { on: false }
    const parsed = JSON.parse(res.stdout)
    return parsed && typeof parsed === "object" ? (parsed as CardStatus) : { on: false }
  } catch {
    return { on: false }
  }
}

export type ApprovalContext = {
  session: {
    get(arg: { sessionID: string }): Promise<SessionInfo>
    hook(name: "prompt", cb: (i: PromptInput) => void | Promise<void>): Promise<unknown>
  }
}

export function approvalHook(config: GateConfig) {
  return define({
    id: unit("approval-shim"),
    async setup(ctx: ApprovalContext) {
      await ctx.session.hook("prompt", async (i) => {
        await recordApprovalIfRoot(config, (sessionID) => ctx.session.get({ sessionID }), i)
      })
    },
  })
}

// --[ 6. setup from the plugin context (D2) ]----------------------------------
//
// Owns: turning what OpenCode hands to setup() into a GateConfig, so the
// entry file carries no machine-specific value. Assumes: the engine dir is
// passed in by entry.ts (derived from its own location). Hands off: the
// registered tool hook, which runs checkToolCall.

export type SetupContext = PluginContext & {
  location: { directory: string }
  // Optional on purpose: absence selects the repo-file fallback.
  mcp?: { list(): Promise<{ data: Array<{ name: string }> }> }
}

// MCP server names, from three sources, in order.
// Source 1, ctx.mcp.list(): present in the 2.2.5 plugin types
// (promise/mcp.d.ts MCPDomain extends McpApi "list"; output is
// {location, data: McpServer[]} with McpServer.name). ESTABLISHED FROM THE
// TYPES ONLY: not run against a live 2.2.5 here. It may be empty or throw if
// servers are not loaded when setup runs, hence the files.
// Source 2, the file named in OPENCODE_CONFIG: a headless run's own config,
// which carries the servers its folder declares.
// Source 3, <ctx.location.directory>/opencode.json. Plain JSON only; JSONC or
// a missing file yields no names.
// A name from an earlier source wins; a disabled server is not a name.
export function serverNamesOf(config: unknown): string[] {
  const mcp = (config as { mcp?: unknown } | null)?.mcp
  if (!mcp || typeof mcp !== "object") return []
  const servers = (mcp as { servers?: unknown }).servers
  // V2 keeps them under `mcp.servers`; V1 put the servers straight under `mcp`.
  const map = (servers && typeof servers === "object" ? servers : mcp) as Record<string, unknown>
  return Object.entries(map)
    .filter(([, value]) => value && typeof value === "object" && !(value as { disabled?: boolean }).disabled)
    .map(([name]) => name)
}

function namesFromFile(path: string): string[] {
  try {
    return serverNamesOf(JSON.parse(readFileSync(path, "utf8")))
  } catch {
    return []
  }
}

export async function mcpServerNames(ctx: SetupContext): Promise<string[]> {
  const names: string[] = []
  const add = (found: string[]) => {
    for (const name of found) if (!names.includes(name)) names.push(name)
  }
  try {
    const listed = await ctx.mcp?.list()
    add((listed?.data ?? []).map((server) => server.name))
  } catch {
    // the files below are enough
  }
  const runConfig = process.env.OPENCODE_CONFIG
  if (runConfig) add(namesFromFile(runConfig))
  add(namesFromFile(join(ctx.location.directory, "opencode.json")))
  return names
}

export async function gateConfig(ctx: SetupContext, engineDir: string): Promise<GateConfig> {
  return { engineDir, cwd: ctx.location.directory, mcpServers: await mcpServerNames(ctx) }
}

// A failed registration throws out of setup: the gate must not half-load.
export async function setupGate(ctx: SetupContext, engineDir: string): Promise<void> {
  const config = await gateConfig(ctx, engineDir)
  await ctx.tool.hook("execute.before", (i) => checkToolCall(config, i))
  await ctx.tool.hook("execute.after", (i) => endCover(i))
}
