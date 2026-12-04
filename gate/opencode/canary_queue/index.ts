// ----------------------------------------------------------------------------
//  FILE     canary_queue/index.ts
//  PURPOSE  Probe plugin for `opencode_gate.py --queue`: queue a prompt from
//           inside a running tool call.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-16
// ----------------------------------------------------------------------------
//  READ     The mailbox wakes a session with `delivery: "queue"` and relies
//           on it waiting for the running turn. The stub records every model
//           request; opencode_gate.judge_queue reads them. Loaded only by the
//           canary, never by the server.
// ----------------------------------------------------------------------------

import { unit } from "../product"

// Kept equal to bin/opencode_gate.py QUEUE_TOOL and QUEUED_TEXT.
export const QUEUE_TOOL = "canary_queue_probe"
export const QUEUED_TEXT = "canary: queued probe"
const HOLD_MS = 2_000

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export default {
  id: unit("canary-queue"),
  setup: async (ctx: any) => {
    await ctx.tool.transform((editor: any) => {
      editor.add({
        name: QUEUE_TOOL,
        description: "Canary probe: queues a prompt, then holds the turn briefly.",
        input: { type: "object", properties: {}, additionalProperties: false },
        options: { codemode: false },
        async execute(_input: unknown, context: any) {
          await ctx.session.prompt({ sessionID: context.sessionID, text: QUEUED_TEXT, delivery: "queue" })
          // Hold the turn so a prompt that does not wait lands inside it.
          await sleep(HOLD_MS)
          return { content: "queued" }
        },
      })
    })
  },
}
