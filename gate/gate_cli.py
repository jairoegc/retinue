# ----------------------------------------------------------------------------
#  FILE     gate_cli.py
#  PURPOSE  The operator's terminal side of the gate: approve a draft, status.
#  PART OF  retinue
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      gate-standalone D3: an approval path that needs no harness's
#           prompt hook. Any harness's blocked call gives a draft id; the
#           operator approves it here, from their own terminal.
#  READ     approve writes the same one-use marker record_approval.py does,
#           and only when every check passes: a terminal on stdin and
#           stdout, no harness or delegated-run marker in the environment,
#           and a typed confirmation after the waiting draft is shown.
#  GOTCHA   The secrets guard refuses any tool call that runs this file
#           with `approve`, so a gated session can't reach it either way.
#           Guard, not sandbox: the checks here are the second fence.
#  GOTCHA   Stdlib only, system python3 (3.10).
# ----------------------------------------------------------------------------
"""The gate's terminal commands.

Usage:
    python3 gate_cli.py approve <draft id>   # from your own terminal only
    python3 gate_cli.py status               # policy, harnesses, drafts, approvals
    python3 gate_cli.py probe claude         # prove Claude Code honours the hooks
    python3 gate_cli.py check-write <path> [--agent-folder <dir>]
                                             # 0: the agent may write it; 1: denied
"""

import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import probes
from common import (
    APPROVAL_TTL_SECONDS,
    APPROVALS_DIR,
    PENDING_DIR,
    PolicyError,
    delegated,
    display_names,
    load_policy,
)
from policy import policy_path
from record_approval import record_approvals

LIMITS = (
    "limits: the gate judges tool calls; it is not a sandbox. Shell rules parse"
    " the literal command text, so eval, sh -c, a variable as the program and"
    " pipes into a shell get past them, and routes no guard sees are out of its"
    " reach."
)

DRAFT_ID = re.compile(r"^[0-9a-f]{12}$")
# Set by the harnesses this gate knows inside their tool shells. One of them
# in the environment means the command came from an agent, not the operator.
HARNESS_MARKERS = (
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "OPENCODE",
    "OPENCODE_SESSION_ID",
    "AI_AGENT",
)


def harness_marker(environ=os.environ) -> str | None:
    return next((name for name in HARNESS_MARKERS if environ.get(name)), None)


def refusal(environ=os.environ, interactive: bool | None = None) -> str | None:
    """Why this process may not approve, or None when it may."""
    marker = harness_marker(environ)
    if marker:
        return f"{marker} is set: this runs inside an agent harness."
    if interactive is None:
        interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not interactive:
        return "not a terminal: approve only from your own shell."
    try:
        found = load_policy()
    except PolicyError as exc:
        return f"the gate policy is unusable ({exc})."
    if found is None:
        return f"no gate policy at {policy_path()}."
    if delegated(found):
        return "this is a delegated run."
    return None


def pending(approval_id: str) -> dict | None:
    try:
        return json.loads((PENDING_DIR / f"{approval_id}.json").read_text())
    except (OSError, ValueError):
        return None


def describe(record: dict | None, now: float) -> str:
    if record is None:
        return "no waiting draft with this id (it may have expired or come from a harness that records none)"
    age = int(now - float(record.get("at", now)))
    return (
        f"{record.get('tool', '?')} on {record.get('target', '?')}"
        f" in {record.get('cwd', '?')}, {age // 60} min {age % 60} s ago"
    )


def approve(
    approval_id: str, ask=input, out=print, environ=os.environ, interactive=None
) -> int:
    gate, _ = display_names()
    approval_id = approval_id.lower()
    if not DRAFT_ID.match(approval_id):
        out(f"{gate}: a draft id is 12 hex characters.")
        return 2
    why = refusal(environ, interactive)
    if why:
        out(f"{gate}: not approved, {why}")
        return 1
    out(f"{gate}: draft {approval_id}: {describe(pending(approval_id), time.time())}")
    if (
        ask("Approve it for one use? Type the id again: ").strip().lower()
        != approval_id
    ):
        out(f"{gate}: not approved.")
        return 1
    record_approvals(f"approve {approval_id}")
    minutes = APPROVAL_TTL_SECONDS // 60
    out(
        f"{gate}: approved {approval_id} (one use, {minutes} min). Retry the identical call."
    )
    return 0


def status(out=print) -> int:
    gate, _ = display_names()
    path = policy_path()
    try:
        found = load_policy()
        state = "current" if found is not None else "missing"
    except PolicyError as exc:
        state = f"unusable: {exc}"
    out(f"{gate}: policy {path}: {state}")
    for harness, _, line in probes.report():
        out(f"harness {harness}: {line}")
    now = time.time()
    drafts = sorted(PENDING_DIR.glob("*.json")) if PENDING_DIR.is_dir() else []
    live = [d for d in drafts if now - d.stat().st_mtime <= APPROVAL_TTL_SECONDS]
    out(f"waiting drafts: {len(live)}")
    for draft in live:
        out(f"  {draft.stem}: {describe(pending(draft.stem), now)}")
    # Expired markers stay on disk until the next approval prunes them.
    markers = list(APPROVALS_DIR.iterdir()) if APPROVALS_DIR.is_dir() else []
    fresh = [m for m in markers if now - m.stat().st_mtime <= APPROVAL_TTL_SECONDS]
    out(f"unused approvals: {len(fresh)}")
    out(LIMITS)
    return 0 if state == "current" else 1


def probe(harness: str, out=print, run=None) -> int:
    """Run a harness's probe and record it; 0 only when it was denied."""
    if harness != "claude":
        out(
            f"no probe here for {harness!r}: OpenCode's is the engine canary, run on every delegation"
        )
        return 2
    import shutil

    import claude_probe

    binary = shutil.which("claude")
    if binary is None:
        out("claude is not installed")
        return 1
    verdict = (run or claude_probe.run_probe)(binary)
    probes.record("claude", verdict.version, verdict.gated, verdict.reason)
    out(
        f"claude {verdict.version}: {'gated' if verdict.gated else 'NOT gated'}: {verdict.reason}"
    )
    return 0 if verdict.gated else 1


def check_write(target: str, folder: str | None = None, environ=os.environ, out=None) -> int:
    """May the agent working in `folder` write `target`? 0 yes, 1 no (why on stderr).

    For tools that write from inside a process the hooks can't see: the same
    answer the write guard gives, with no approval path (a denial is final
    here; the operator grants the folder instead). Read-only.
    """
    from guard_write_grants import folder_denial, own_folder

    out = out or (lambda line: print(line, file=sys.stderr))
    gate, _ = display_names()
    folder_path = Path(folder or environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    path = Path(target).expanduser()
    if not path.is_absolute():
        path = folder_path / path
    stale = False
    try:
        found = load_policy()
    except PolicyError as exc:
        found, stale = exc.stale, True
    agent_id = found.agent_for_dir(folder_path) if found else None
    if agent_id is None:
        why = folder_denial(own_folder(folder_path), path)
    else:
        routine_env = found.data.get("routine_env")
        routine = environ.get(routine_env) if routine_env else None
        why = found.write_denial(agent_id, path, routine, grants=not stale)
    if why:
        out(f"{gate}: write denied, {why}")
        return 1
    return 0


def main(argv: list) -> int:
    if len(argv) == 3 and argv[1] == "approve":
        return approve(argv[2])
    if len(argv) in (3, 5) and argv[1] == "check-write":
        if len(argv) == 5 and argv[3] != "--agent-folder":
            print(__doc__, file=sys.stderr)
            return 2
        return check_write(argv[2], argv[4] if len(argv) == 5 else None)
    if len(argv) == 2 and argv[1] == "status":
        return status()
    if len(argv) == 3 and argv[1] == "probe":
        return probe(argv[2])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
