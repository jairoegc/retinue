# ----------------------------------------------------------------------------
#  FILE     record_approval.py
#  PURPOSE  UserPromptSubmit hook: turn the operator's `approve <id>` into a marker.
#  PART OF  retinue
#  CREATED  2026-10-16
# ----------------------------------------------------------------------------
#  WHY      UserPromptSubmit fires only on a prompt typed by the operator,
#           never on model output. Agents can't write the marker dir
#           (guard_secrets denies it), so the marker is the operator's yes.
#  GOTCHA   `claude -p` also fires this hook with the orchestrator's prompt;
#           the policy's delegated env var keeps those from counting.
#  GOTCHA   No usable policy, no approvals: without it there is no way to
#           tell a delegated prompt from the operator's.
# ----------------------------------------------------------------------------

import json
import re
import sys
import time

from common import (
    APPROVAL_TTL_SECONDS,
    APPROVALS_DIR,
    PENDING_DIR,
    delegated,
    display_names,
    load_policy,
)

# A line of its own, so quoting a blocked message back doesn't approve it.
APPROVE_LINE = re.compile(
    r"^\s*approve\s+([0-9a-f]{12})\s*$", re.IGNORECASE | re.MULTILINE
)


def record_approvals(prompt: str) -> list:
    approval_ids = [match.lower() for match in APPROVE_LINE.findall(prompt)]
    if approval_ids:
        APPROVALS_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    for approval_id in approval_ids:
        (APPROVALS_DIR / approval_id).write_text(str(time.time()))
        # Approved means no longer waiting: the pet stops queueing at the gate.
        try:
            (PENDING_DIR / f"{approval_id}.json").unlink(missing_ok=True)
        except OSError:
            pass
    return approval_ids


def main() -> None:
    # Failing here is safe: no marker means the write stays blocked.
    loaded = load_policy()
    if loaded is None or delegated(loaded):
        return
    event = json.load(sys.stdin)
    approval_ids = record_approvals(event.get("prompt", ""))
    if approval_ids:
        gate, _ = display_names()
        minutes = APPROVAL_TTL_SECONDS // 60
        # Plain stdout from UserPromptSubmit is added to the model's context.
        sys.stdout.write(
            f"{gate}: operator approval recorded for {', '.join(approval_ids)} "
            f"(one use, {minutes} min). Retry the identical call.\n"
        )


if __name__ == "__main__":
    main()
