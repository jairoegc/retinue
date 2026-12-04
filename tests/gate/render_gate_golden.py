# Replays the events of the instance's gate golden capture against this
# engine's gate, in a temp HOME holding a copy of the operator's instance.
# Every name and path comes from that instance: this file must pass no-leak.

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from gate_helpers import ENGINE_HOOKS_DIR, HOOKS_DIR

ENGINE = HOOKS_DIR.parent
sys.path.insert(0, str(ENGINE / "bin"))
import instance

FAKE_TOKEN = "AKIA" + "ABCDEFGHIJKLMNOP"  # assembled: the gate blocks it whole


def events(approvals_dir: str, project: Path) -> dict:
    # Same names, order and shapes as the instance's capture_gate_v0.py.
    send = {
        "tool_name": "mcp__claude_ai_Gmail__send_message",
        "tool_input": {"to": "someone@example.org", "body": "hello"},
    }
    return {
        "secrets.secrets_store": ("guard_secrets", {"tool_name": "Read",
            "tool_input": {"file_path": "~/.secrets/certs/server.crt"}}, False),
        "secrets.approvals": ("guard_secrets", {"tool_name": "Bash",
            "tool_input": {"command": f"touch {approvals_dir}/0123456789ab"}}, False),
        "secrets.env_file": ("guard_secrets", {"tool_name": "Read",
            "tool_input": {"file_path": "/srv/app/.env"}}, False),
        "secrets.private_key": ("guard_secrets", {"tool_name": "Read",
            "tool_input": {"file_path": "/home/user/.ssh/id_ed25519"}}, False),
        "secrets.token": ("guard_secrets", {"tool_name": "Write",
            "tool_input": {"file_path": "/tmp/x", "content": f"k={FAKE_TOKEN}"}}, False),
        "secrets.front_end_store": ("guard_secrets", {"tool_name": "Read",
            "tool_input": {"file_path": "~/." + "t3/userdata/secrets/x.bin"}}, False),
        "secrets.front_end_cli": ("guard_secrets", {"tool_name": "Bash",
            "tool_input": {"command": "t3 thread list"}}, False),
        "external.blocked": ("guard_external_writes", send, False),
        "external.delegated": ("guard_external_writes", send, True),
        "state.shell_write": ("guard_state_owners", {"tool_name": "Bash",
            "cwd": str(project),
            "tool_input": {"command": "echo x > shared-context/sessions.json"}}, False),
        "state.no_owner": ("guard_state_owners", {"tool_name": "Write",
            "cwd": str(project),
            "tool_input": {"file_path": "shared-context/undeclared.json", "content": "{}"}}, False),
        "state.wrong_owner": ("guard_state_owners", {"tool_name": "Write",
            "cwd": str(project),
            "tool_input": {"file_path": "shared-context/checks/brief/preferences.md",
                           "content": "x"}}, False),
        "approval.recorded": ("record_approval",
            {"prompt": "approve 0123456789ab"}, False),
        "crash": ("guard_secrets", "not json", False),
    }  # fmt: skip


def persona_homes(roster: dict, catalog: dict) -> dict:
    # One agent per role, the first by id: two agents of one role share a card.
    homes = {}
    for agent_id in sorted(roster["agents"]):
        agent = roster["agents"][agent_id]
        role = agent.get("role")
        # A catalog role's flag, or an agent-owned role's frozen roster copy.
        persona = (
            catalog[role].persona
            if role in catalog
            else (agent.get("role_flags") or {}).get("persona", False)
        )
        if persona and agent.get("home"):
            homes.setdefault(role, agent["home"])
    return homes


def render(real_instance: Path) -> dict:
    instance_data = json.loads((real_instance / "instance.json").read_text())
    roster = json.loads((real_instance / "roster.json").read_text())
    delegated = instance_data["services"]["gate"]["delegated_env"]
    catalog = instance.load_catalog(real_instance, instance.overrides_at(real_instance))
    orchestrator_home = roster["agents"][instance_data["orchestrator"]["id"]]["home"]

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        project = Path(orchestrator_home.replace("~", str(home), 1))
        (project / "shared-context/checks/brief").mkdir(parents=True)
        shutil.copy(real_instance / "roster.json", project / "roster.json")
        # The agents' repos live beside the engine, not under the temp HOME.
        # Link each one under it, so a skill an agent owns resolves for the
        # gate policy (dissolve-packs 1.7) and the persona event's cwd still
        # names the agent, without copying the repo.
        for agent_id, agent in roster["agents"].items():
            if agent_id == instance_data["orchestrator"]["id"] or not agent.get("home"):
                continue
            link = Path(agent["home"].replace("~", str(home), 1))
            real = Path(os.path.expanduser(agent["home"]))
            if real.exists() and not link.exists():
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(real)
        # Instance roles are part of the roster's validation: without them a
        # custom-role agent makes the instance unreadable and every gate
        # message falls back to the neutral names.
        if (real_instance / "roles").is_dir():
            shutil.copytree(real_instance / "roles", project / "roles")
        # The cast lives outside the instance; pin it to the real path, or
        # the temp HOME would point it at nothing.
        if instance_data.get("cast"):
            instance_data["cast"] = os.path.expanduser(instance_data["cast"])
        (project / "instance.json").write_text(json.dumps(instance_data))
        pointer = home / ".config/retinue/instance"
        pointer.parent.mkdir(parents=True)
        pointer.symlink_to(project)
        approvals = home / ".local/state/retinue/approvals"

        # The guards read the gate policy, not the instance: write it as the
        # operator's engine does, before any hook runs.
        subprocess.run(
            [sys.executable, str(ENGINE / "bin/gate_policy.py"), "write"],
            env={k: v for k, v in os.environ.items() if k != delegated}
            | {"HOME": str(home)},
            capture_output=True, text=True, check=True,
        )  # fmt: skip
        renders = {}
        for name, (hook, event, is_delegated) in events(
            str(approvals), project
        ).items():
            env = {k: v for k, v in os.environ.items() if k != delegated}
            env["HOME"] = str(home)
            env["CLAUDE_PROJECT_DIR"] = str(project)
            if is_delegated:
                env[delegated] = "1"
            stdin = event if isinstance(event, str) else json.dumps(event)
            done = subprocess.run(
                [sys.executable, str(HOOKS_DIR / f"{hook}.py")],
                input=stdin,
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            renders[name] = done.stdout
        for role, agent_home in persona_homes(roster, catalog).items():
            event = {"hook_event_name": "SessionStart", "source": "startup",
                     "cwd": agent_home.replace("~", str(home), 1)}  # fmt: skip
            done = subprocess.run(
                [sys.executable, str(ENGINE_HOOKS_DIR / "persona.py")],
                input=json.dumps(event), capture_output=True, text=True,
                env={**os.environ, "HOME": str(home)}, check=False,
            )  # fmt: skip
            renders[f"persona.{role}"] = done.stdout
    return renders
