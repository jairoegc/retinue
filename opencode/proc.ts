// ----------------------------------------------------------------------------
//  FILE     proc.ts
//  PURPOSE  Run one helper process with stdin and a timeout.
//  PART OF  retinue (opencode)
//  CREATED  2026-11-29
// ----------------------------------------------------------------------------
//  WHY      The retinue plugin's own copy of gate/opencode/gate.ts
//           runProcess: the two plugins share no module graph (handle.ts),
//           and the gate is meant to ship apart from the engine.
// ----------------------------------------------------------------------------

import { spawn } from "node:child_process"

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
