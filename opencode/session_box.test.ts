import { describe, expect, test } from "bun:test"
import { registerSessionBox, type Ask } from "./session_box"

function harness(sessions: Record<string, any>, refuse: (r: any) => string = () => "") {
  const hooks: Record<string, (i: any) => Promise<void>> = {}
  const asked: any[] = []
  const hook = async (name: string, cb: any) => {
    hooks[name] = cb
  }
  const ctx = { session: { get: async ({ sessionID }: any) => sessions[sessionID], hook }, tool: { hook } }
  const ask: Ask = async (request) => {
    asked.push(request)
    const reason = refuse(request)
    return { allowed: !reason, reason }
  }
  return { ctx, ask, hooks, asked }
}

const sessions = {
  root: { location: { directory: "/r/a" } },
  child: { parentID: "root", location: { directory: "/r/b" } },
}

describe("session box", () => {
  test("records parents first, once", async () => {
    const h = harness(sessions)
    await registerSessionBox(h.ctx, h.ask)
    await h.hooks.context({ sessionID: "child" })
    await h.hooks.context({ sessionID: "child" })

    expect(h.asked.map((r) => [r.session, r.parent])).toEqual([["root", undefined], ["child", "root"]])
  })

  test("a refused path throws the reason", async () => {
    const h = harness(sessions, (r) => (r.action === "check" ? "it belongs to another org" : ""))
    await registerSessionBox(h.ctx, h.ask)

    await expect(h.hooks["execute.before"]({ sessionID: "root", tool: "read", input: {} })).rejects.toThrow("another org")
  })

  test("a tool with no path is not asked about", async () => {
    const h = harness(sessions)
    await registerSessionBox(h.ctx, h.ask)
    await h.hooks["execute.before"]({ sessionID: "root", tool: "webfetch", input: {} })

    expect(h.asked).toEqual([])
  })

  test("a guard that cannot answer refuses the call", async () => {
    const h = harness(sessions)
    await registerSessionBox(h.ctx, async () => {
      throw new Error("the session guard did not answer")
    })

    await expect(h.hooks["execute.before"]({ sessionID: "root", tool: "write", input: {} })).rejects.toThrow("did not answer")
  })
})
