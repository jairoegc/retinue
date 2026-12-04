// ----------------------------------------------------------------------------
//  FILE     knowledge.test.ts
//  PURPOSE  Tests for knowledge.ts: formatting, the caller's identity, and one
//           round trip through the real bin/knowledge.py.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-16
// ----------------------------------------------------------------------------
//  READ     The python seam is a fake api except in the last section, which
//           runs knowledge.py with HOME pointed at a temp dir and the neutral
//           instance.example, so nothing touches the operator's docs.
// ----------------------------------------------------------------------------

import { afterAll, beforeAll, expect, test } from "bun:test"
import { mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import {
  hitsResult,
  KNOWLEDGE_TOOL,
  knowledgeResult,
  proposeResult,
  projectsResult,
  pythonApi,
  readResult,
  registerKnowledge,
} from "./knowledge"

const ENGINE = resolve(import.meta.dir, "..")

async function registered(api: (r: Record<string, unknown>) => Promise<any>) {
  const added: any[] = []
  const session = {
    get: async ({ sessionID }: { sessionID: string }) =>
      sessionID === "ses_known"
        ? { id: sessionID, location: { directory: "/repo/acme/docs" } }
        : { id: sessionID },
  }
  await registerKnowledge(
    { tool: { transform: async (cb: any) => cb({ add: (t: any) => added.push(t) }) }, session } as any,
    "/engine",
    { api },
  )
  const tool = (name: string) => added.find((t) => t.name === name)
  return { tool, added }
}

// --[ 1. formatting ]----------------------------------------------------------

test("a search shows the id, the revision and the matching line", () => {
  const text = hitsResult({
    hits: [
      { document: "acme/docs/std.md", revision: "sha256:ab12", score: 7, title: "Standards", line: 4, snippet: "snake_case" },
    ],
  })
  expect(text).toContain("acme/docs/std.md (score 7, sha256:ab12)")
  expect(text).toContain("line 4: snake_case")
})

test("an empty search says so instead of printing nothing", () => {
  expect(hitsResult({ hits: [] })).toContain("No matches")
})

test("a read names the heading and carries the text", () => {
  const text = readResult({ document: "acme/docs/std.md", heading: "Naming", revision: "sha256:ab12", text: "## Naming\n\nbody" })
  expect(text).toContain("acme/docs/std.md — Naming (sha256:ab12)")
  expect(text).toContain("body")
})

test("a proposal says the document is unchanged", () => {
  const text = proposeResult({ proposal: "/p/x.md", document: "acme/docs/std.md", revision: "sha256:ab12", added: 2, removed: 1 })
  expect(text).toContain("Proposal written to /p/x.md")
  expect(text).toContain("+2 -1")
  expect(text).toContain("unchanged")
})

test("projects list their roots", () => {
  expect(projectsResult({ projects: [{ project: "acme", roots: ["/repo/acme/docs"] }] })).toBe(
    "acme: /repo/acme/docs",
  )
  expect(projectsResult({ projects: [] })).toContain("No project")
})

test("a stale revision is refused and the retry is spelled out", () => {
  const text = knowledgeResult({ error: "acme/docs/std.md is at sha256:ff", code: "stale_revision" }, "propose")
  expect(text).toContain("Refused:")
  expect(text).toContain("Read it again")
})

test("any other refusal is shown verbatim", () => {
  expect(knowledgeResult({ error: "no such document", code: "not_found" }, "read")).toBe("Refused: no such document")
})

// --[ 2. the tool ]------------------------------------------------------------

test("one tool, not in Code Mode", async () => {
  const { added } = await registered(async () => ({}))
  expect(added.map((t) => t.name)).toEqual([KNOWLEDGE_TOOL])
  expect(added[0].options).toEqual({ codemode: false })
})

test("the session folder names the caller, never the model's input", async () => {
  const seen: any[] = []
  const { tool } = await registered(async (r) => {
    seen.push(r)
    return { hits: [] }
  })
  await tool(KNOWLEDGE_TOOL)!.execute(
    { action: "search", project: "acme", query: "x", directory: "/forged/elsewhere" },
    { sessionID: "ses_known" },
  )
  expect(seen[0].directory).toBe("/repo/acme/docs")
})

test("a session with no folder is refused before any request", async () => {
  let called = 0
  const { tool } = await registered(async () => {
    called += 1
    return {}
  })
  const out = await tool(KNOWLEDGE_TOOL)!.execute({ action: "projects" }, { sessionID: "ses_unknown" })
  expect(called).toBe(0)
  expect(out.content).toContain("Refused")
})

// --[ 3. the real python ]-----------------------------------------------------

let home = ""
let docs = ""
const previous = process.env.HOME

beforeAll(() => {
  home = mkdtempSync(join(tmpdir(), "retinue-knowledge-"))
  const inst = join(home, "inst")
  mkdirSync(join(home, ".config/retinue"), { recursive: true })
  const fs = require("node:fs")
  fs.cpSync(join(ENGINE, "instance.example"), inst, { recursive: true })
  symlinkSync(inst, join(home, ".config/retinue/instance"))
  docs = join(home, "repo/acme/docs")
  mkdirSync(docs, { recursive: true })
  writeFileSync(join(docs, "standards.md"), "# Standards\n\n## Naming\n\nUse snake_case.\n")
  const instance = JSON.parse(fs.readFileSync(join(inst, "instance.json"), "utf8"))
  instance.repo_root = join(home, "repo")
  instance.orgs = { acme: { knowledge: [docs] } }
  instance.knowledge = { proposals: join(home, "proposals") }
  writeFileSync(join(inst, "instance.json"), JSON.stringify(instance))
  process.env.HOME = home
})

afterAll(() => {
  if (previous === undefined) delete process.env.HOME
  else process.env.HOME = previous
})

test("one round trip: search, read and a refused stale proposal", async () => {
  const api = pythonApi(ENGINE)
  const found = await api({ action: "search", project: "acme", query: "snake" })
  expect(found.hits[0].document).toBe(join(home, "repo/acme/docs/standards.md").replace(home + "/repo/", ""))
  const read = await api({ action: "read", project: "acme", document: found.hits[0].document, heading: "Naming" })
  expect(read.text).toContain("Use snake_case")
  const stale = await api({
    action: "propose",
    project: "acme",
    document: found.hits[0].document,
    expected_revision: "sha256:0000",
    change: "gone",
  })
  expect(stale.code).toBe("stale_revision")
})
