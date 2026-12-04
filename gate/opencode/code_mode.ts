// ----------------------------------------------------------------------------
//  FILE     code_mode.ts
//  PURPOSE  Judge a Code Mode `execute` payload before the guards see a tool
//           name they cannot trust.
//  PART OF  retinue (gate/opencode)
//  CREATED  2026-11-11
// ----------------------------------------------------------------------------
//  WHY      OpenCode routes every Code Mode tool call through one `execute`
//           tool, so a summon arrived at the guards as an unknown tool and
//           cost an approval it did not deserve. This file reads the payload
//           instead of guessing.
//  READ     Fail closed: only a payload whose calls are all allow-listed is
//           allowed through, and even then the secrets guard reads the text.
//           Anything else falls back to the old path (unknown tool, approval).
//  GOTCHA   A static scan is not a sandbox. `tools[name]()` and any dynamic
//           access are refused outright, and a payload with no call at all is
//           refused too: silence is not evidence.
//  FORM     Two call shapes are read: `tools.name(` and `tools.namespace.name(`.
//           A namespaced call is named `namespace.name`, the Code Mode catalog's
//           own name, and the allow-list holds those qualified names, so
//           `tools.other.session_rename(` never borrows `opencode.session_rename`.
//           A top-level name is its own name. Bracket access stays refused.
// ----------------------------------------------------------------------------

import { tool } from "./product"

// The only tools a Code Mode payload may call without an approval. Each entry
// is a state change the operator asked for, in this household and nowhere
// else: summing a session, and naming one (a title leaves the machine with no
// content but itself).
// Names are qualified: a top-level tool is its own name, a namespaced one is
// `<namespace>.<name>` as the Code Mode catalog writes it (design D2). So
// `tools.other.session_rename(` never borrows `opencode.session_rename`.
export const CODE_MODE_ALLOWED: ReadonlySet<string> = new Set([
  tool("spawn"),
  tool("close"),
  "opencode.session_rename",
])

export type CodeVerdict = { allowed: boolean; reason: string; calls: string[] }

// `tools.name(` or `tools.namespace.name(`; group 1 is the namespace, if any.
const CALL = /\btools\s*\.\s*(?:([A-Za-z0-9_]+)\s*\.\s*)?([A-Za-z0-9_]+)\s*\(/g
const INDEXED = /\btools\s*\[/
// A payload that reaches for the tools object any other way than `tools.name(`
// is not inspectable, so it is not allowed.
const SUSPICIOUS = /\btools\b(?!\s*\.\s*[A-Za-z0-9_]+\s*\()/

// A string literal cannot call anything, and prose mentioning "tools" made
// the scan refuse honest payloads. Code inside a string is inert; blank it out
// before judging what is code.
const STRING = /"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`/g

export function stripStrings(code: string): string {
  return (code ?? "").replace(STRING, '""')
}

export function inspectCodeMode(code: string): CodeVerdict {
  const text = stripStrings(code)
  if (INDEXED.test(text)) {
    return { allowed: false, reason: "indexed access to tools", calls: [] }
  }
  const calls = [...text.matchAll(CALL)].map((m) => (m[1] ? `${m[1]}.${m[2]}` : m[2]))
  if (calls.length === 0) {
    return { allowed: false, reason: "no tool call in the payload", calls }
  }
  const disallowed = calls.filter((name) => !CODE_MODE_ALLOWED.has(name))
  if (disallowed.length > 0) {
    return {
      allowed: false,
      reason: `calls ${[...new Set(disallowed)].join(", ")}`,
      calls,
    }
  }
  if (SUSPICIOUS.test(text.replace(CALL, " "))) {
    return { allowed: false, reason: "tools used other than as tools.name(", calls }
  }
  return { allowed: true, reason: "", calls }
}
