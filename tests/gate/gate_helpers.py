# Shared by the gate tests. Not in conftest.py: tests/ already has one, and
# `from conftest import ...` would be ambiguous between the two.

from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent.parent.parent / "gate"
# The engine's own hooks (persona, session context), outside the gate.
ENGINE_HOOKS_DIR = HOOKS_DIR.parent / "hooks"
DELEGATED_ENV = "RETINUE_DELEGATED"


def decision(result: dict | None) -> str:
    if result is None:
        return "allow"
    return result["hookSpecificOutput"]["permissionDecision"]


def reason(result: dict | None) -> str:
    return result["hookSpecificOutput"]["permissionDecisionReason"]
