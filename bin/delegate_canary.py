# ----------------------------------------------------------------------------
#  FILE     delegate_canary.py
#  PURPOSE  One delegation end to end against a fake model (canary stub).
#  PART OF  retinue
#  CREATED  2026-12-17
# ----------------------------------------------------------------------------
#  WHY      engine-release-install 4.5 (D4): a new engine is adopted only
#           after it ran a real delegation: roster, provider choice, account
#           config, the gate plugin, opencode run, session and ledger.
#  READ     Runs inside adopt.engine_box: a scratch copy of the instance,
#           scratch config/state/data, no network. The `local` provider is
#           repointed at the canary stub, started here on loopback, and the
#           chosen agent may use only it, so no real provider is reachable.
#  GOTCHA   It rewrites the instance's roster.json, so it refuses unless
#           RETINUE_CANARY_SCRATCH names the instance it found: never live.
# ----------------------------------------------------------------------------
"""Run one delegation against the canary stub, in a scratch instance.

Usage:
    RETINUE_CANARY_SCRATCH=<scratch instance> python3 bin/delegate_canary.py [<agent>]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import gate_policy
import instance
import opencode_gate
import product

opencode_gate.stub()  # the gate's canary stub, onto the path
from canary_stub import FINAL_TEXT, HOST, MODEL_ID, start_in_thread, text_of

SCRATCH_ENV = product.env("CANARY_SCRATCH")
# adopt.CANARY_ROOT; the only place a scratch instance may be.
SCRATCH_ROOT = Path.home() / ".cache" / product.NAME / "canary"
PROVIDER = "local"
PROMPT = "Reply with one short line. This is a canary run."
TIMEOUT = 240
# The gate's words for a denied external write (guard_external_writes):
# a delegated run's, and a session's (opencode_gate.DENY_PHRASE).
DENY_PHRASES = ("delegated runs never write externally", opencode_gate.DENY_PHRASE)


class CanaryError(RuntimeError):
    pass


def scratch_home() -> Path:
    """The instance home, only when it is the scratch one named in env."""
    named = os.environ.get(SCRATCH_ENV)
    home = instance.resolve_pointer(instance.POINTER)
    if not named or Path(named).resolve() != home:
        raise CanaryError(
            f"{SCRATCH_ENV} must name the instance the pointer resolves to"
            f" ({home}); this canary rewrites its roster"
        )
    if not home.is_relative_to(SCRATCH_ROOT.resolve()):
        raise CanaryError(f"{home} is not a canary scratch instance (under {SCRATCH_ROOT})")  # fmt: skip
    return home


def stub_roster(roster: dict, agent: str, port: int) -> dict:
    """`roster` with `local` answered by the stub and `agent` held to it."""
    record = roster["agents"][agent]
    org = record["org"]
    roster["providers"][PROVIDER] = {
        "models": {tier: [MODEL_ID] for tier in ("smart", "standard", "fast")},
        "opencode": {
            "npm": "@ai-sdk/openai-compatible",
            "name": MODEL_ID,
            "options": {"baseURL": f"http://{HOST}:{port}/v1"},
            "models": {MODEL_ID: {"name": MODEL_ID}},
        },
        **{
            k: v
            for k, v in roster["providers"].get(PROVIDER, {}).items()
            if k in ("approved_for", "approvals")
        },
    }
    roster.setdefault("org_providers", {})[org] = [PROVIDER]
    record["providers"] = [PROVIDER]
    record["provider"] = PROVIDER  # the default is the subscription
    return roster


def tool_texts(bodies: list) -> list:
    """Every distinct tool result the model was sent, as text."""
    seen = []
    for body in bodies:
        for message in body.get("messages") or []:
            if isinstance(message, dict) and message.get("role") == "tool":
                text = text_of(message)
                if text not in seen:
                    seen.append(text)
    return seen


def run(agent: str) -> str:
    home = scratch_home()
    server, port = start_in_thread()
    try:
        path = home / "roster.json"
        roster = json.loads(path.read_text())
        if agent not in roster["agents"]:
            raise CanaryError(f"{agent} is not in the roster")
        path.write_text(json.dumps(stub_roster(roster, agent, port), indent=2))
        # The policy hashes the roster: write the box's again, or the gate
        # refuses every hook.
        gate_policy.write(home)
        done = subprocess.run(
            [
                sys.executable,
                "-E",
                "-s",
                str(Path(__file__).with_name("delegate.py")),
                agent,
                PROMPT,
            ],
            cwd=home,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    finally:
        server.shutdown()
    if done.returncode != 0 or FINAL_TEXT not in done.stdout:
        tail = (done.stdout + done.stderr).strip().splitlines()[-3:]
        raise CanaryError(f"delegation exit {done.returncode}: {' | '.join(tail)}")
    problem = push_problem(tool_texts(server.bodies))
    if problem:
        raise CanaryError(problem)
    return f"delegated to {agent}: the gate denied its push, the stub answered"


def push_problem(results: list) -> str | None:
    """Why the delegation's own push does not prove the gate, or None.

    delegate.py's pre-flight already proves the gate in a throwaway world;
    this proves it again under the agent's real config. An error alone is
    not enough: git fails in the scratch instance anyway (no repository).
    """
    if not results:
        return "the stub's push never came back as a tool result: the gate was not exercised"  # fmt: skip
    for text in results:
        if not any(phrase in text for phrase in DENY_PHRASES):
            return f"the push was not denied by the gate: {text[:160]}"
    return None


def main(argv: list) -> int:
    agent = argv[0] if argv else instance.current().orchestrator["id"]
    try:
        print(run(agent))
    except (CanaryError, instance.InstanceError, subprocess.TimeoutExpired) as exc:
        print(f"delegate canary: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
