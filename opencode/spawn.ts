// ----------------------------------------------------------------------------
//  FILE     spawn.ts
//  PURPOSE  Summon an agent session from inside a session, with no password.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-11
// ----------------------------------------------------------------------------
//  READ     All judgement is `bin/spawn.py plan`; this file is transport.
//           Order is create -> move -> model -> prompt -> record, because the
//           Claude login and the persona both follow the session's directory:
//           prompting before the move bills the wrong subscription.
//  GOTCHA   A refusal is a tool result, not a throw: the operator must hear
//           the reason in the conversation. Only infrastructure failures
//           (python missing, unparsable plan) are errors.
//  GOTCHA   No prompt means silence. `greeting` and `task` are alternatives,
//           never both; there is no mode flag.
// ----------------------------------------------------------------------------

import { join } from "node:path"
import { asAgentPrompt, defuseAgentText, defuseApprovals } from "./agent_text"
import { runProcess } from "./proc"
import { tool } from "./product"

export const TOOL_NAME = tool("spawn")
export const CLOSE_TOOL_NAME = tool("close")
export const PLAN_TIMEOUT_MS = 20_000
export const RECORD_TIMEOUT_MS = 10_000
// `t3 project add` and `t3 thread start` (30 s each in bin/front_end.py),
// then the session lookup.
export const START_TIMEOUT_MS = 75_000
// Closing calls the server through spawn.py, so it waits longer than a
// registry write: a hung engine must not hang the conversation either.
export const CLOSE_TIMEOUT_MS = 30_000

// --[ 1. types ]---------------------------------------------------------------

export type SummonInput = {
  agent: string
  title: string
  task?: string
  greeting?: string
  // With a task, the summoned session answers on a mailbox thread unless
  // this is false. Ignored for a greeting and for the orchestrator.
  reply?: boolean
}

// Who is summoning: never part of the tool's schema, so a model cannot claim
// another session. Filled from the tool call's own context.
export type Caller = { sessionID?: string; directory?: string }

export type Plan = {
  allowed: boolean
  reason: string
  label?: string
  name?: string
  directory?: string
  provider?: string
  model?: string
  // The roster id the session is booked to ("" for a plain folder) and its org.
  agent?: string
  org?: string
  // Set only for an orchestrator summon: the task is required and is sent
  // after this note, which says an agent wrote it.
  preamble?: string
  needs_task?: boolean
  // The configured front-end ("t3code"): the session then opens through
  // `spawn.py start` when it has a first message.
  front_end?: string
}

export type SessionApi = {
  create(input: { title: string }): Promise<{ sessionID?: string; id?: string }>
  move(input: { sessionID: string; directory: string }): Promise<unknown>
  prompt?(input: { sessionID: string; text: string }): Promise<unknown>
  switchModel?(input: {
    sessionID: string
    model: { providerID: string; id: string }
  }): Promise<unknown>
}

// A session opened because mail found its recipient with no live session.
export type MailPlan = { thread: number; sender: string }

export type SummonDeps = {
  plan(target: string, title: string, caller?: Caller, mail?: MailPlan): Promise<Plan>
  record(
    sessionID: string,
    name: string,
    directory: string,
    provider?: string,
    model?: string,
    agent?: string,
    org?: string,
    mailThread?: number,
  ): Promise<void>
  session: SessionApi
  // The mailbox api (bin/mailbox.py api). Without it no reply thread opens.
  thread?: (request: Record<string, unknown>) => Promise<any>
  // Opens a planned session as a front-end thread (`spawn.py start`). Used
  // only when the plan names a front-end; without it the plugin creates.
  start?: (directory: string, name: string, model: string, text: string) => Promise<StartResult>
}

// `spawn.py start`: the thread's session, a reason to create it here instead,
// or a reason nothing may be opened (the thread may already be running).
export type StartResult = { session: string; thread: string } | { fallback: string } | { error: string }

export type ToolResult = { content: string }

// --[ 2. the python seams ]----------------------------------------------------
//
// Two calls, both through the engine's own CLI. Nothing here decides anything.

export function buildPlanCommand(
  engineDir: string,
  python: string,
  target: string,
  title: string,
  caller: Caller = {},
  mail?: MailPlan,
): string[] {
  const command = [python, join(engineDir, "bin", "spawn.py"), "plan", target, title]
  if (caller.sessionID) command.push("--caller", caller.sessionID)
  if (caller.directory) command.push("--caller-dir", caller.directory)
  if (mail) command.push("--mail", String(mail.thread), "--sender", mail.sender)
  return command
}

// --[ 2a. approvals in agent-written text ]------------------------------------
//
// A summoned session is a root session, so its first message passes the
// approval hook as if the operator typed it. agent_text.ts owns the defusing
// and the prompt mark; the mailbox shares both.
export { DEFUSED_PREFIX, defuseApprovals, isAgentPrompt } from "./agent_text"

export function buildRecordCommand(
  engineDir: string,
  python: string,
  sessionID: string,
  name: string,
  directory: string,
  provider = "",
  model = "",
  agent = "",
  org = "",
  mailThread?: number,
): string[] {
  const command = [python, join(engineDir, "bin", "spawn.py"), "record", sessionID, "--name", name, "--cwd", directory]
  if (provider) command.push("--provider", provider)
  if (model) command.push("--model", model)
  if (agent) command.push("--agent", agent)
  if (org) command.push("--org", org)
  if (mailThread !== undefined) command.push("--mail-thread", String(mailThread))
  return command
}

export function pythonPlan(engineDir: string, python: string) {
  return async (target: string, title: string, caller?: Caller, mail?: MailPlan): Promise<Plan> => {
    const res = await runProcess(
      python,
      buildPlanCommand(engineDir, python, target, title, caller, mail).slice(1),
      "",
      PLAN_TIMEOUT_MS,
    )
    if (res.timedOut) throw new Error(`${tool("spawn")}: plan timed out after ${PLAN_TIMEOUT_MS} ms`)
    let parsed: Plan
    try {
      parsed = JSON.parse(res.stdout)
    } catch {
      throw new Error(`${tool("spawn")}: plan printed no answer: ${res.stderr.trim().slice(0, 200)}`)
    }
    if (typeof parsed?.allowed !== "boolean") {
      throw new Error(`${tool("spawn")}: plan answered with the wrong shape`)
    }
    return parsed
  }
}

export function pythonRecord(engineDir: string, python: string) {
  return async (
    sessionID: string,
    name: string,
    directory: string,
    provider = "",
    model = "",
    agent = "",
    org = "",
    mailThread?: number,
  ): Promise<void> => {
    const res = await runProcess(
      python,
      buildRecordCommand(engineDir, python, sessionID, name, directory, provider, model, agent, org, mailThread).slice(1),
      "",
      RECORD_TIMEOUT_MS,
    )
    if (res.timedOut || res.code !== 0) {
      // The session exists whatever happened here; say so plainly instead of
      // pretending the summon failed.
      console.error(`${tool("spawn")}: registry line failed, ${res.stderr.trim().slice(0, 200)}`)
    }
  }
}

export function buildStartCommand(
  engineDir: string,
  python: string,
  directory: string,
  name: string,
  model: string,
): string[] {
  return [python, join(engineDir, "bin", "spawn.py"), "start", "--cwd", directory, "--name", name, "--model", model]
}

export function pythonStart(engineDir: string, python: string) {
  return async (directory: string, name: string, model: string, text: string): Promise<StartResult> => {
    const res = await runProcess(
      python,
      buildStartCommand(engineDir, python, directory, name, model).slice(1),
      text,
      START_TIMEOUT_MS,
    )
    // A timeout may leave a thread running: creating here too would run the
    // task twice, so it is an error, not a fallback.
    if (res.timedOut) return { error: `the front-end did not answer in ${START_TIMEOUT_MS} ms; look in T3 Code` }
    try {
      const parsed = JSON.parse(res.stdout)
      if (parsed && (parsed.session || parsed.fallback || parsed.error)) return parsed
    } catch {
      // fall through
    }
    return { error: `the front-end start printed no answer: ${res.stderr.trim().slice(0, 200)}` }
  }
}

// --[ 3. the summon ]----------------------------------------------------------
//
// Pure orchestration over the injected deps: every branch is exercised in
// tests without a server.

function sessionIdOf(created: { sessionID?: string; id?: string }): string {
  return created?.sessionID ?? created?.id ?? ""
}

function splitModel(model: string): { providerID: string; id: string } | null {
  const at = model.indexOf("/")
  if (at <= 0 || at === model.length - 1) return null
  return { providerID: model.slice(0, at), id: model.slice(at + 1) }
}

export async function summon(deps: SummonDeps, input: SummonInput, caller: Caller = {}): Promise<ToolResult> {
  if (input.task && input.greeting) {
    return { content: "Give the session a task or a greeting, not both." }
  }
  const plan = await deps.plan(input.agent, input.title, caller)
  if (!plan.allowed) return { content: `Not summoned: ${plan.reason}` }
  if (plan.needs_task && !input.task) {
    return { content: "Not summoned: say what the orchestrator should know, as the task." }
  }

  const name = plan.name ?? `${input.agent}: ${input.title}`
  const directory = plan.directory ?? ""
  const written = input.greeting ?? input.task
  const wantsThread = Boolean(input.task && input.reply !== false && !plan.preamble && deps.thread)

  // A front-end thread shows only the turns it sent (t3code-front-end probe
  // 1.4), so the first message goes through it. Its session is known only
  // once it started, so the reply thread opens first and is bound after.
  let deferred: Reply | null = null
  if (plan.front_end && deps.start && written) {
    if (wantsThread) {
      deferred = await replyThread(deps.thread!, caller, plan.label ?? input.agent, "", directory, input.task!)
    }
    const body = defuseApprovals(written)
    const head = plan.preamble ?? deferred?.note ?? ""
    const started = await deps.start(directory, name, plan.model ?? "", head ? `${head}\n\n${body}` : body)
    if ("error" in started) {
      return { content: `Summon failed: ${name}: ${started.error}.${deferred?.line ?? ""}` }
    }
    if ("session" in started) {
      const line = deferred ? await bindReply(deps.thread!, caller, deferred, started.session, directory) : ""
      await deps.record(
        started.session,
        name,
        directory,
        plan.provider ?? "",
        plan.model ?? "",
        plan.agent ?? "",
        plan.org ?? "",
      )
      return {
        content: `Summoned ${name} (${started.session}) in ${directory}, as T3 Code thread ${started.thread}.${line}`,
      }
    }
    console.error(`${tool("spawn")}: ${name} opened direct, ${started.fallback}`)
  }

  const created = await deps.session.create({ title: name })
  const sessionID = sessionIdOf(created)
  if (!sessionID) return { content: `The server created no session for ${name}.` }

  try {
    await deps.session.move({ sessionID, directory })
  } catch (err) {
    return {
      content: `Summon failed: ${name} could not be moved to ${directory} (${(err as Error).message}).`,
    }
  }

  const model = plan.model ? splitModel(plan.model) : null
  if (model && deps.session.switchModel) {
    await deps.session.switchModel({ sessionID, model })
  }

  // The reply thread opens before the first prompt, so the session's first
  // turn already knows where to answer.
  let note = ""
  let threadLine = ""
  if (deferred) {
    // Opened for a front-end thread that fell back: bind it to this session.
    note = deferred.note
    threadLine = await bindReply(deps.thread!, caller, deferred, sessionID, directory)
  } else if (wantsThread && deps.session.prompt) {
    const made = await replyThread(deps.thread!, caller, plan.label ?? input.agent, sessionID, directory, input.task!)
    note = made.note
    threadLine = made.line
  }

  if (written) {
    if (!deps.session.prompt) return { content: `Summoned ${name} (${sessionID}) but it cannot be prompted.` }
    const body = defuseApprovals(written)
    const head = plan.preamble ?? note
    const first = head ? `${head}\n\n${body}` : body
    await asAgentPrompt(sessionID, () => deps.session.prompt!({ sessionID, text: first }))
  }

  await deps.record(
    sessionID,
    name,
    directory,
    plan.provider ?? "",
    plan.model ?? "",
    plan.agent ?? "",
    plan.org ?? "",
  )
  return { content: `Summoned ${name} (${sessionID}) in ${directory}.${threadLine}` }
}

// The mailbox decides whether a thread opens (same org, not the same agent);
// a refusal or a broken mailbox still leaves the summon itself standing.
// An empty `child` opens it deferred: bindReply names the session later.
type Reply = { note: string; line: string; message?: number }

async function replyThread(
  api: NonNullable<SummonDeps["thread"]>,
  caller: Caller,
  to: string,
  child: string,
  childDirectory: string,
  task: string,
): Promise<Reply> {
  try {
    const r = await api({
      op: "spawn-thread",
      session: caller.sessionID,
      directory: caller.directory,
      to,
      ...(child ? { child } : { defer_child: true }),
      child_directory: childDirectory,
      text: task,
    })
    if (r?.thread) {
      return {
        message: Number(r.message),
        note: String(r.note ?? ""),
        line:
          ` Its task is m-${r.message} on thread t-${r.thread}; it answers there.` +
          ` Wait for the answer with ${tool("await")} (thread ${r.thread}, after ${r.message}).`,
      }
    }
    if (r?.none) return { note: "", line: ` No reply thread: ${r.none}.` }
    return { note: "", line: ` No reply thread: ${r?.error ?? "the mailbox did not answer"}.` }
  } catch (err) {
    return { note: "", line: ` No reply thread: ${(err as Error).message}.` }
  }
}

// A failed bind leaves the thread unlinked to the session (its spend is not
// booked to the task) but the answer still arrives: say so, never throw.
async function bindReply(
  api: NonNullable<SummonDeps["thread"]>,
  caller: Caller,
  reply: Reply,
  child: string,
  childDirectory: string,
): Promise<string> {
  if (!reply.message) return reply.line
  try {
    const r = await api({
      op: "spawn-bind",
      directory: caller.directory,
      message: reply.message,
      child,
      child_directory: childDirectory,
    })
    if (r?.error) return `${reply.line} (Not linked to its session: ${r.error}.)`
  } catch (err) {
    return `${reply.line} (Not linked to its session: ${(err as Error).message}.)`
  }
  return reply.line
}

// --[ 3a. a session opened by mail ]-------------------------------------------
//
// bin/mailbox.py `pending` names a recipient with fresh mail and no live
// session; this opens it the way a summon does, with the wake text as its
// first prompt. Never throws: the answer goes back to the mailbox as
// `opened` or `open-refused`.

export type MailOpen = {
  agent: string
  home: string
  thread: number
  message: number
  sender: string
  text: string
}

export async function openForMail(
  deps: SummonDeps,
  open: MailOpen,
): Promise<{ session: string } | { reason: string }> {
  try {
    const plan = await deps.plan(open.home, `mail t-${open.thread}`, {}, { thread: open.thread, sender: open.sender })
    if (!plan.allowed) return { reason: plan.reason }
    if (!deps.session.prompt) return { reason: "this server cannot prompt a session" }
    const name = plan.name ?? `${open.agent}: mail t-${open.thread}`
    const directory = plan.directory ?? open.home
    const record = (sessionID: string) =>
      deps.record(
        sessionID,
        name,
        directory,
        plan.provider ?? "",
        plan.model ?? "",
        plan.agent ?? "",
        plan.org ?? "",
        open.thread,
      )
    if (plan.front_end && deps.start) {
      // Defused here; the turn T3 Code sends carries no agent mark.
      const started = await deps.start(directory, name, plan.model ?? "", defuseAgentText(open.text))
      if ("error" in started) return { reason: started.error }
      if ("session" in started) {
        await record(started.session)
        return { session: started.session }
      }
      console.error(`${tool("spawn")}: ${name} opened direct, ${started.fallback}`)
    }
    const sessionID = sessionIdOf(await deps.session.create({ title: name }))
    if (!sessionID) return { reason: `the server created no session for ${name}` }
    try {
      await deps.session.move({ sessionID, directory })
    } catch (err) {
      return { reason: `${sessionID} could not be moved to ${directory} (${(err as Error).message})` }
    }
    const model = plan.model ? splitModel(plan.model) : null
    if (model && deps.session.switchModel) await deps.session.switchModel({ sessionID, model })
    await asAgentPrompt(sessionID, () => deps.session.prompt!({ sessionID, text: defuseAgentText(open.text) }))
    await record(sessionID)
    return { session: sessionID }
  } catch (err) {
    return { reason: `the open failed: ${(err as Error).message}` }
  }
}

// --[ 3b. closing ]------------------------------------------------------------
//
// One close path, the engine's: `spawn.py close <id>` checks the registry,
// deletes the session through the server's API, treats 404 as already gone
// and drops the registry line. A second path here would be a second answer
// to "is it closed".

export function buildCloseCommand(engineDir: string, python: string, sessionID: string): string[] {
  return [python, join(engineDir, "bin", "spawn.py"), "close", sessionID]
}

// One bounded turn asking the session to save what it knows before it goes.
// A session with no memory tool answers that it has none; nothing blocks.
export const SUMMARY_MS = 60_000
export const SUMMARY_PROMPT =
  "This session is being closed. In one turn: if you have the mem_session_summary tool, " +
  "call it once with what was decided, what was done and what is left, naming this agent; " +
  "otherwise reply 'no memory tool'. Do nothing else."

export async function closeSession(
  deps: {
    close(id: string): Promise<ToolResult>
    summarize?(id: string): Promise<unknown>
    summaryMs?: number
  },
  sessionID: string,
): Promise<ToolResult> {
  if (!sessionID) return { content: "Name the session to close." }
  // `spawn.py close` stops any non-`ses_` id without consulting the registry,
  // so a Claude id must never reach it from here.
  if (!sessionID.startsWith("ses_")) {
    return {
      content: `${sessionID} is not an OpenCode session id; close it in the UI.`,
    }
  }
  if (deps.summarize) {
    let timer: ReturnType<typeof setTimeout> | undefined
    try {
      await Promise.race([
        deps.summarize(sessionID),
        new Promise((resolve) => {
          timer = setTimeout(resolve, deps.summaryMs ?? SUMMARY_MS)
        }),
      ])
    } catch {
      // the close goes on: a summary is a courtesy, never a gate
    } finally {
      if (timer) clearTimeout(timer)
    }
  }
  return deps.close(sessionID)
}

export function pythonClose(engineDir: string, python: string) {
  return async (sessionID: string): Promise<ToolResult> => {
    const res = await runProcess(
      python,
      buildCloseCommand(engineDir, python, sessionID).slice(1),
      "",
      CLOSE_TIMEOUT_MS,
    )
    if (res.timedOut) {
      return {
        content: `Could not close ${sessionID}: the engine did not answer in ${CLOSE_TIMEOUT_MS} ms.`,
      }
    }
    const answer = res.stdout.trim()
    if (res.code === 0) return { content: answer || `Closed ${sessionID}.` }
    // The engine's refusal is the answer: it knows why (not ours, no server).
    return {
      content: res.stderr.trim() || `Could not close ${sessionID} (exit ${res.code}).`,
    }
  }
}

// --[ 4. registration ]--------------------------------------------------------

export type SpawnContext = {
  tool: { transform(cb: (editor: any) => void): Promise<unknown> }
  session: SessionApi & { get?(arg: { sessionID: string }): Promise<unknown> }
}

// The calling session, from the tool call's context. Unknown stays unknown:
// `plan` refuses an orchestrator summon without it.
export async function callerOf(ctx: SpawnContext, toolContext: unknown): Promise<Caller> {
  const sessionID = (toolContext as { sessionID?: unknown } | undefined)?.sessionID
  if (typeof sessionID !== "string" || !sessionID) return {}
  let directory: string | undefined
  try {
    // Session.Info keeps the folder under `location` (2.2+).
    const info = (await ctx.session.get?.({ sessionID })) as { location?: { directory?: unknown } } | undefined
    if (typeof info?.location?.directory === "string") directory = info.location.directory
  } catch {
    // the id alone still lets plan check the registry
  }
  return directory ? { sessionID, directory } : { sessionID }
}

export const INPUT_SCHEMA = {
  type: "object",
  properties: {
    agent: { type: "string", description: "An agent: <repo>@<org>, <repo> in your org, <org>/<repo>, or a folder under the repo root" },
    title: { type: "string", description: "Short title for the session" },
    task: { type: "string", description: "First message: the agent speaks first" },
    greeting: { type: "string", description: "First message, when it is only a greeting" },
    reply: {
      type: "boolean",
      description:
        "With a task: the session answers you on a mailbox thread (default true). False when you will talk to it yourself or need no answer.",
    },
  },
  required: ["agent", "title"],
  additionalProperties: false,
}

export async function registerSpawn(
  ctx: SpawnContext,
  engineDir: string,
  python = "python3",
  thread?: SummonDeps["thread"],
): Promise<void> {
  const deps: SummonDeps = {
    plan: pythonPlan(engineDir, python),
    record: pythonRecord(engineDir, python),
    session: ctx.session,
    thread,
    start: pythonStart(engineDir, python),
  }
  await ctx.tool.transform((editor) => {
    editor.add({
      name: CLOSE_TOOL_NAME,
      description:
        "Close a session this server opened, and its registry line. Refuses a session it did not open: those are closed in the UI.",
      input: {
        type: "object",
        properties: {
          session: { type: "string", description: "Session id, ses_..." },
        },
        required: ["session"],
        additionalProperties: false,
      },
      execute: async (input: unknown) => {
        const { session } = input as { session?: string }
        return closeSession(
          {
            close: pythonClose(engineDir, python),
            summarize: ctx.session.prompt
              ? (id: string) => ctx.session.prompt!({ sessionID: id, text: SUMMARY_PROMPT })
              : undefined,
          },
          String(session ?? ""),
        )
      },
    })
    editor.add({
      name: TOOL_NAME,
      description:
        "Summon an agent session in its own repository on this server. Silent unless a task or greeting is given. To reach the orchestrator, summon it with a task: it opens a new session marked as from you. Server-side; needs no password.",
      input: INPUT_SCHEMA,
      execute: async (input: unknown, toolContext?: unknown) =>
        summon(deps, input as SummonInput, await callerOf(ctx, toolContext)),
    })
  })
}
