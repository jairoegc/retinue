// ----------------------------------------------------------------------------
//  FILE     knowledge.ts
//  PURPOSE  Agent tools over the org's approved Markdown: search, read, propose.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-16
// ----------------------------------------------------------------------------
//  READ     All judgement is `bin/knowledge.py api` (roots, revisions, who
//           may read what); this file is transport and formatting.
//  READ     The agent is never taken from the model's input: the session's
//           folder names it, exactly as the mailbox does.
//  GOTCHA   A refusal is a tool result, not a throw: the agent must read the
//           reason and re-read the document when its revision is stale.
// ----------------------------------------------------------------------------

import { join } from "node:path"
import { runProcess } from "./proc"
import { callerOf, type SpawnContext } from "./spawn"
import { tool } from "./product"

export const KNOWLEDGE_TOOL = tool("knowledge")
export const API_TIMEOUT_MS = 20_000

export type KnowledgeApi = (request: Record<string, unknown>) => Promise<any>

export function pythonApi(engineDir: string, python = "python3"): KnowledgeApi {
  return async (request) => {
    const res = await runProcess(
      python,
      [join(engineDir, "bin", "knowledge.py"), "api"],
      JSON.stringify(request),
      API_TIMEOUT_MS,
    )
    if (res.timedOut) return { error: `knowledge did not answer within ${API_TIMEOUT_MS} ms` }
    try {
      return JSON.parse(res.stdout)
    } catch {
      return { error: `knowledge answered nothing readable: ${res.stderr.trim().slice(0, 200)}` }
    }
  }
}

// --[ 1. formatting ]----------------------------------------------------------

export function hitsResult(r: any): string {
  const hits: any[] = r?.hits ?? []
  if (hits.length === 0) return "No matches. Try fewer or broader terms."
  return hits
    .map(
      (hit) =>
        `${hit.document} (score ${hit.score}, ${hit.revision})\n` +
        `  ${hit.title}\n` +
        `  line ${hit.line}: ${hit.snippet}`,
    )
    .join("\n\n")
}

export function readResult(r: any): string {
  const heading = r.heading ? ` — ${r.heading}` : ""
  return `${r.document}${heading} (${r.revision})\n\n${r.text}`
}

export function proposeResult(r: any): string {
  return (
    `Proposal written to ${r.proposal}\n` +
    `${r.document} at ${r.revision}: +${r.added} -${r.removed} lines. The document is unchanged; ` +
    "the operator applies it after review."
  )
}

export function projectsResult(r: any): string {
  const list: any[] = r?.projects ?? []
  if (list.length === 0) return "No project has knowledge roots."
  return list.map((item) => `${item.project}: ${(item.roots ?? []).join(", ")}`).join("\n")
}

export function knowledgeResult(result: any, action: string): string {
  if (result?.error) {
    const hint = result.code === "stale_revision" ? " Read it again before proposing." : ""
    return `Refused: ${result.error}${hint}`
  }
  if (action === "search") return hitsResult(result)
  if (action === "read") return readResult(result)
  if (action === "propose") return proposeResult(result)
  return projectsResult(result)
}

// --[ 2. the tool ]------------------------------------------------------------

export const INPUT_SCHEMA = {
  type: "object",
  properties: {
    action: {
      type: "string",
      enum: ["search", "read", "propose", "projects"],
      description: "search a project's Markdown, read a document or heading, propose a draft, or list projects",
    },
    project: { type: "string", description: "The org whose knowledge to read, e.g. acme" },
    query: { type: "string", description: "search: the words to look for" },
    limit: { type: "number", description: "search: how many hits (default 10, max 50)" },
    document: {
      type: "string",
      description: "read/propose: the document id, a path under the repo root",
    },
    heading: { type: "string", description: "read: only this heading's section" },
    expected_revision: {
      type: "string",
      description: "propose: the revision the read returned; a stale one is refused",
    },
    change: { type: "string", description: "propose: the full proposed content of the document" },
  },
  required: ["action"],
  additionalProperties: false,
}

export async function registerKnowledge(
  ctx: SpawnContext,
  engineDir: string,
  options: { python?: string; api?: KnowledgeApi } = {},
): Promise<void> {
  const api = options.api ?? pythonApi(engineDir, options.python)

  await ctx.tool.transform((editor) => {
    editor.add({
      name: KNOWLEDGE_TOOL,
      description:
        "Read your org's approved Markdown instead of guessing: search it, read a document or one heading, or propose an update as a draft with a revision check. Proposals never edit the document.",
      input: INPUT_SCHEMA,
      options: { codemode: false },
      async execute(input: any, context: unknown) {
        const caller = await callerOf(ctx, context)
        if (!caller.directory) {
          return { content: "Refused: this session's folder could not be read, so it has no org." }
        }
        // Fields picked one by one: the caller's identity never comes from
        // the model's input.
        const result = await api({
          action: input?.action,
          project: input?.project,
          query: input?.query,
          limit: input?.limit,
          document: input?.document,
          heading: input?.heading,
          expected_revision: input?.expected_revision,
          change: input?.change,
          directory: caller.directory,
        })
        return { content: knowledgeResult(result, input?.action) }
      },
    })
  })
}
