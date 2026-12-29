import { describe, expect, test } from "bun:test"
import { registerSessionRegistry } from "./session_registry"

function harness(sessions: Record<string, any>) {
  const hooks: Record<string, (i: any) => Promise<void>> = {}
  const reports: any[] = []
  let finish = () => {}
  const ctx = {
    session: {
      get: async ({ sessionID }: any) => sessions[sessionID],
      wait: () => new Promise<void>((resolve) => (finish = resolve)),
      hook: async (name: string, cb: any) => {
        hooks[name] = cb
      },
    },
  }
  const report = async (record: any) => void reports.push(record)
  return { ctx, report, hooks, reports, idle: async () => (finish(), await Bun.sleep(1)) }
}

const sessions = {
  root: { title: "T", location: { directory: "/r/a" } },
  child: { parentID: "root", location: { directory: "/r/a" } },
}

describe("session registry", () => {
  test("busy once per turn, then idle, carrying the mark", async () => {
    const h = harness(sessions)
    const onPrompt = await registerSessionRegistry(h.ctx, h.report)
    onPrompt({ sessionID: "root", prompt: { text: "[front-mark:0123456789abcdef]\nhi" } })
    await h.hooks.context({ sessionID: "root" })
    await h.hooks.context({ sessionID: "root" })
    await h.idle()

    expect(h.reports.map((r) => [r.busy, r.title, r.mark])).toEqual([
      [true, "T", "0123456789abcdef"],
      [false, "T", "0123456789abcdef"],
    ])
  })

  test("a child session is recorded with its parent", async () => {
    const h = harness(sessions)
    await registerSessionRegistry(h.ctx, h.report)
    await h.hooks.context({ sessionID: "child" })

    expect(h.reports.map((r) => r.parent)).toEqual(["root"])
  })

  test("a failed report does not stop the session", async () => {
    const h = harness(sessions)
    await registerSessionRegistry(h.ctx, async () => {
      throw new Error("disk full")
    })

    await h.hooks.context({ sessionID: "root" })
  })
})
