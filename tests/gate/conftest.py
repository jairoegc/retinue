# Hooks run as real subprocesses with HOME pointed at a temp dir: that is how
# Claude Code runs them, and every path the gate uses hangs off HOME, the
# instance pointer and the policy file included. Each test gets a fresh
# neutral instance; run_hook regenerates the gate policy from it whenever
# its files changed, as the engine's write paths do, and removes the policy
# when the test removed the instance pointer.

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from gate_helpers import DELEGATED_ENV, HOOKS_DIR

GENERATOR = HOOKS_DIR.parent / "bin" / "gate_policy.py"
SOURCE_NAMES = {
    "instance.json",
    "roster.json",
    "grants.json",
    "agent.json",
    # The state migration's marker: flipping it moves the state folder.
    "instance-slim.json",
}

RunHook = Callable[..., dict | None]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture(autouse=True)
def instance_dir(home: Path) -> Path:
    # The orchestrator's repo is the instance, as in a real setup.
    inst = home / "repo/agents/chief"
    (inst / "shared-context").mkdir(parents=True)
    (inst / "instance.json").write_text(
        json.dumps(
            {
                "operator": {"name": "Operator", "timezone": "UTC"},
                "orgs": {},
                "orchestrator": {
                    "id": "chief@personal",
                    "display": "Chief",
                    "session_prefix": "chief",
                },
                "unit_prefix": "retinue-job",
                "services": {
                    "gate": {
                        "agent": "warden@personal",
                        "settings": "~/repo/agents/warden/.claude/settings.json",
                        "delegated_env": DELEGATED_ENV,
                    },
                    "swarm": {"agent": "swarm@personal", "budget_command": ["true"]},
                },
            }
        )
    )
    (inst / "roster.json").write_text(
        json.dumps(
            {
                "agents": {
                    "chief@personal": {
                        "role": "orchestrator",
                        "home": str(inst),
                        "persona": "Chief",
                    },
                    "swarm@personal": {
                        "role": "swarm",
                        "home": str(home / "repo/agents/swarm"),
                        "persona": "Swarm",
                    },
                    "warden@personal": {
                        "role": "gate",
                        "home": str(home / "repo/agents/warden"),
                        "persona": "Warden",
                    },
                    "planner@acme": {
                        "role": "planner",
                        "home": str(home / "repo/acme/planning"),
                        "persona": "Planner",
                    },
                    "ledger@personal": {
                        "role": "finance",
                        "home": str(home / "repo/agents/ledger"),
                        "persona": "Ledger",
                        "trusted_mcp": {
                            "budgetapp": {"by": "operator", "on": "2026-01-01"}
                        },
                    },
                },
                "state_files": {"sessions.json": "chief@personal"},
            }
        )
    )
    pointer = home / ".config/retinue/instance"
    pointer.parent.mkdir(parents=True)
    pointer.symlink_to(inst)
    return inst


def policy_file(home: Path) -> Path:
    return home / ".config/retinue-gate/gate.json"


def source_fingerprint(home: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(home.rglob("*")):
        if path.name in SOURCE_NAMES and path.is_file():
            digest.update(str(path).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


@pytest.fixture
def sync_policy(home: Path) -> Callable[[], None]:
    """Regenerate the policy when the instance changed; drop it with the pointer."""
    seen = {"print": None}

    def sync() -> None:
        pointer = home / ".config/retinue/instance"
        if not pointer.exists():
            # A test without an instance has no policy either, unless it
            # wrote one by hand after removing the pointer.
            if seen["print"] is not None:
                policy_file(home).unlink(missing_ok=True)
                seen["print"] = None
            return
        now = source_fingerprint(home)
        if now == seen["print"]:
            return
        seen["print"] = now
        env = {k: v for k, v in os.environ.items() if k != DELEGATED_ENV}
        env["HOME"] = str(home)
        # A failed generation leaves the old policy: stale, so the gate
        # fails closed, as it would for the operator.
        subprocess.run(
            [sys.executable, str(GENERATOR), "write"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    return sync


@pytest.fixture(autouse=True)
def _policy_under_home(home: Path, monkeypatch) -> None:
    # Hooks derive the policy path from HOME; point the override at the same
    # file, so in-process calls and subprocesses read one policy.
    monkeypatch.setenv("RETINUE_GATE_POLICY", str(policy_file(home)))


@pytest.fixture(autouse=True)
def initial_policy(instance_dir: Path, sync_policy) -> None:
    # The operator always has a policy from before the change under test:
    # a test that breaks the instance meets a stale policy, not none.
    sync_policy()


@pytest.fixture
def run_hook(home: Path, sync_policy) -> RunHook:
    raw = hook_runner(home)

    def run(*args, **kwargs) -> dict | None:
        sync_policy()
        return raw(*args, **kwargs)

    return run


@pytest.fixture
def run_raw(home: Path) -> RunHook:
    """run_hook without the policy sync: for tests that break the policy."""
    return hook_runner(home)


def hook_runner(home: Path) -> RunHook:
    def run(
        script: str,
        event: dict,
        delegated: bool = False,
        project_dir: str = "",
        path: str = "",
    ) -> dict | None:
        env = {k: v for k, v in os.environ.items() if k != DELEGATED_ENV}
        env["HOME"] = str(home)
        if path:
            # Where a bare program name is found (twg stubs).
            env["PATH"] = path
        if delegated:
            env[DELEGATED_ENV] = "1"
        if project_dir:
            env["CLAUDE_PROJECT_DIR"] = project_dir
        done = subprocess.run(
            [sys.executable, str(HOOKS_DIR / script)],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        out = done.stdout.strip()
        if not out:
            return None
        return json.loads(out) if out.startswith("{") else {"text": out}

    return run
