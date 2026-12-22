# Shared by the gate tests. Not in conftest.py: tests/ already has one, and
# `from conftest import ...` would be ambiguous between the two.

import os
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2]
# The gate the engine runs with: the engine carries no copy of its own
# (engine-release-install 4.4); tests/conftest.py fixes RETINUE_GATE_DIR.
HOOKS_DIR = Path(os.environ["RETINUE_GATE_DIR"]) / "gate"
# The engine's own hooks (persona, session context), outside the gate.
ENGINE_HOOKS_DIR = ENGINE / "hooks"
DELEGATED_ENV = "RETINUE_DELEGATED"


def decision(result: dict | None) -> str:
    if result is None:
        return "allow"
    return result["hookSpecificOutput"]["permissionDecision"]


def reason(result: dict | None) -> str:
    return result["hookSpecificOutput"]["permissionDecisionReason"]
