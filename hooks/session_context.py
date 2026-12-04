# ----------------------------------------------------------------------------
#  FILE     session_context.py
#  PURPOSE  Answer one OpenCode session: may it run, and with which rules.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      The OpenCode plugin is TypeScript; the approval decision and the
#           rules assembly live in bin/session_context.py. This is the thin
#           JSON-in, JSON-out door between them.
#  READ     stdin  {"cwd": str, "model": {"providerID": str, "id": str}}
#           stdout {"allowed": bool, "reason": str, "text": str}
#  GOTCHA   Fail CLOSED, the opposite of persona.py: any error, bad JSON or
#           missing field is a refusal. Exit code is always 0 so the caller
#           reads the verdict, not a crash. The rules text is stdout only.
# ----------------------------------------------------------------------------

import json
import sys
from pathlib import Path

from retinue_hooks import load_instance

# --[ 1. verdict ]-------------------------------------------------------------
#
# Owns the stdin-to-verdict mapping. Assumes nothing about files; the
# decision and the text come from bin/session_context.py.


def _refused(reason: str) -> dict:
    return {"allowed": False, "reason": reason, "text": ""}


def verdict_for(event: dict) -> dict:
    # Late import: bin/ is on sys.path only once retinue_hooks has loaded.
    import session_context

    cwd = event["cwd"]
    provider_id = event["model"]["providerID"]
    if not isinstance(cwd, str) or not isinstance(provider_id, str):
        raise TypeError("cwd and model.providerID must be strings")
    loaded = load_instance()
    if loaded is None:
        # No instance, nothing to enforce here: allow with no rules. The
        # tool guards fail closed on their own.
        return {"allowed": True, "reason": "", "text": ""}
    decision = session_context.decide(loaded, Path(cwd), provider_id)
    return {
        "allowed": decision.allowed,
        "reason": decision.reason,
        "text": decision.text,
    }


# --[ 2. main ]----------------------------------------------------------------


def main() -> None:
    try:
        out = verdict_for(json.load(sys.stdin))
    # Broad on purpose: any failure means "refuse the session".
    except Exception as exc:  # noqa: BLE001
        out = _refused(f"session context failed: {type(exc).__name__}: {exc}")
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    main()
