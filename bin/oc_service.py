#!/usr/bin/env python3
# ----------------------------------------------------------------------------
#  FILE     oc_service.py
#  PURPOSE  Install, ensure and keep healthy the operator's OpenCode server.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      One server replaces the per-agent Remote Control units, so it has
#           to start at boot with no terminal, come back after a crash, and
#           hold exactly one orchestrator session.
#  READ     The server password lives in <account>/server.env, mode 0600,
#           inside the account folder the gate refuses to sessions. This
#           module writes it once and never prints it.
#  GOTCHA   `ensure` runs from ExecStartPost with a leading dash in the unit:
#           it must never fail the start, because a restart loop on a slow
#           boot hides the server from the operator entirely.
# ----------------------------------------------------------------------------
"""Manage the OpenCode server unit.

Usage:
    python3 bin/oc_service.py install [--hostname ADDR] [--opencode-bin PATH]
    python3 bin/oc_service.py ensure [--wait SECONDS]
    python3 bin/oc_service.py health
"""

import argparse
import base64
import getpass
import json
import logging
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import cast
import instance
import product
from agent_match import agent_from_folder
from headless_opencode import DEFAULT_ACCOUNTS_ROOT, account_dir
from oc_serve import DEFAULT_PORT, SERVER_USERNAME

logger = logging.getLogger("oc_service")

UNIT_NAME = product.unit("opencode.service")
HEALTH_UNIT = product.unit("opencode-health.service")
SPEND_UNIT = product.unit("spend.service")
SPEND_TIMER = product.unit("spend.timer")
HEALTH_TIMER = product.unit("opencode-health.timer")
UNIT_DIR = Path.home() / ".config/systemd/user"
STATE_FILE = product.state_dir() / "opencode-session.json"
ENV_FILE_NAME = "server.env"
HEALTH_TICK_SECONDS = 120
RESTART_AFTER_FAILURES = 2
STATE_FIELDS = ("session", "title", "checked_at", "address")

# --[ 1. paths and password ]--------------------------------------------------
#
# Everything that knows where the server keeps its state. One place only.

# The environment name the server and the client both honour. Kept as a
# constant so no other module repeats the literal.
PASSWORD_VAR = "OPENCODE_SERVER_PASSWORD"


def server_account(root: Path = DEFAULT_ACCOUNTS_ROOT) -> Path:
    return account_dir("server", product.NAME, root)


def env_file(root: Path = DEFAULT_ACCOUNTS_ROOT) -> Path:
    return server_account(root) / ENV_FILE_NAME


def write_env_file(path: Path, password: str) -> bool:
    """Write the server's env file once, 0600. True when it was created.

    Raises:
        ValueError: the password is empty.
    """
    if not password:
        raise ValueError("refusing to write an empty password")
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{PASSWORD_VAR}={password}\n")
    path.chmod(0o600)
    return True


def read_password(path: Path) -> str:
    """Read the password from the env file; never logged by any caller."""
    for line in path.read_text().splitlines():
        if line.startswith(f"{PASSWORD_VAR}="):
            return line.split("=", 1)[1]
    raise ValueError(f"{path} has no {PASSWORD_VAR} line")


# --[ 2. unit text ]-----------------------------------------------------------
#
# Renderers, pure: paths in, unit text out.

UNIT_TEMPLATE = """\
[Unit]
Description=OpenCode server for the operator
After=network-online.target

[Service]
WorkingDirectory={home}
EnvironmentFile={env_file}
Environment=PATH={path}
Environment={config_var}={config_file}
# The bind address is the tailnet's: after a reboot tailscaled may not have
# it yet, and a bind to a missing address fails the start. Wait for it.
ExecStartPre=/bin/sh -c 'for i in $(seq 1 30); do tailscale ip -4 >/dev/null 2>&1 && exit 0; sleep 1; done; exit 1'
ExecStart={python} {serve} --hostname {hostname} --port {port} --opencode-bin {opencode_bin}
# Never fails the start: a slow boot must not become a restart loop.
ExecStartPost=-{python} {service} ensure --wait 20
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""

HEALTH_SERVICE_TEMPLATE = """\
[Unit]
Description=OpenCode server health check

[Service]
Type=oneshot
EnvironmentFile={env_file}
Environment={config_var}={config_file}
ExecStart={python} {service} health
"""

HEALTH_TIMER_TEMPLATE = """\
[Unit]
Description=OpenCode server health check every {seconds}s

[Timer]
OnUnitActiveSec={seconds}
OnBootSec=60
AccuracySec=10s

[Install]
WantedBy=timers.target
"""

CONFIG_VAR = "OPENCODE_CONFIG"


def unit_path(python: str, home: Path) -> str:
    """The PATH every session on the server inherits.

    The user's own `~/.local/bin` comes first: CLIs installed per user (uv,
    ruff, company CLIs) live there, and a login shell's PATH never reaches a
    systemd unit, so without it agents cannot run what the operator can.
    """
    return f"{home / '.local/bin'}:{Path(python).parent}:/usr/local/bin:/usr/bin:/bin"


def render_unit(
    *,
    python: str,
    serve: str,
    service: str,
    hostname: str,
    port: int,
    opencode_bin: str,
    env_file: Path,
    config_file: Path,
    home: Path,
    path: str,
) -> str:
    return UNIT_TEMPLATE.format(
        python=python,
        serve=serve,
        service=service,
        hostname=hostname,
        port=port,
        opencode_bin=opencode_bin,
        env_file=env_file,
        config_file=config_file,
        home=home,
        path=path,
        config_var=CONFIG_VAR,
    )


SPEND_SERVICE_TEMPLATE = """\
[Unit]
Description=Record OpenCode session spend in the ledger

[Service]
Type=oneshot
ExecStart={python} {spend}
"""

SPEND_TIMER_TEMPLATE = """\
[Unit]
Description=Record OpenCode session spend every {seconds}s

[Timer]
OnUnitActiveSec={seconds}
OnBootSec=120
AccuracySec=30s

[Install]
WantedBy=timers.target
"""

SPEND_TICK_SECONDS = 300


def render_spend_units(*, python: str, spend: str) -> tuple[str, str]:
    service = SPEND_SERVICE_TEMPLATE.format(python=python, spend=spend)
    timer = SPEND_TIMER_TEMPLATE.format(seconds=SPEND_TICK_SECONDS)
    return service, timer


def render_health_units(
    *, python: str, service: str, env_file: Path, config_file: Path
) -> tuple[str, str]:
    service_text = HEALTH_SERVICE_TEMPLATE.format(
        python=python, service=service, env_file=env_file, config_file=config_file,
        config_var=CONFIG_VAR,
    )  # fmt: skip
    timer_text = HEALTH_TIMER_TEMPLATE.format(seconds=HEALTH_TICK_SECONDS)
    return service_text, timer_text


def write_if_changed(path: Path, text: str) -> bool:
    """Write a file unless its content already matches. True when written."""
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def tailscale_ipv4(run=subprocess.run) -> str:
    """Return the machine's Tailscale IPv4.

    Raises:
        RuntimeError: tailscale is missing or reports no address.
    """
    try:
        done = run(
            ["tailscale", "ip", "-4"], capture_output=True, text=True, check=False
        )
    except OSError as exc:
        raise RuntimeError(f"tailscale is not installed: {exc}") from exc
    address = (done.stdout or "").strip().splitlines()
    if done.returncode != 0 or not address:
        raise RuntimeError("tailscale reports no IPv4 address; is the tailnet up?")
    return address[0].strip()


# --[ 3. the API ]-------------------------------------------------------------
#
# The only HTTP in this module. Bearer-free: basic auth with the server's
# username and the password this module just read. Nothing logs the header.

INSTRUCTIONS_KEY = product.unit("rules")


def split_model(model: str) -> dict:
    """`<providerID>/<modelID>[#<variant>]` as the API's model object.

    Raises:
        RuntimeError: no provider part.
    """
    reference, _, variant = model.partition("#")
    provider, _, model_id = reference.partition("/")
    if not provider or not model_id:
        raise RuntimeError(f"model {model!r} is not <provider>/<model>")
    result = {"providerID": provider, "id": model_id}
    if variant:
        result["variant"] = variant
    return result


class ServerClient:
    def __init__(self, address: str, port: int, password: str, timeout: float = 5.0):
        self.address, self.port, self.timeout = address, port, timeout
        token = base64.b64encode(f"{SERVER_USERNAME}:{password}".encode()).decode()
        self._auth = f"Basic {token}"

    def _call(
        self, method: str, path: str, body: dict | None = None
    ) -> tuple[int, dict | list | None]:
        url = f"http://{self.address}:{self.port}{path}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", self._auth)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as answer:
                raw = answer.read().decode() or "{}"
                return answer.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            return exc.code, None
        except (urllib.error.URLError, TimeoutError, ValueError):
            return 0, None

    def list_sessions(self) -> list[dict]:
        status, payload = self._call("GET", "/api/session")
        if status != 200 or not isinstance(payload, dict):
            raise RuntimeError(f"session list failed (status {status})")
        data = payload.get("data", payload)
        return data if isinstance(data, list) else []

    def create_session(self, title: str) -> str:
        status, payload = self._call("POST", "/api/session", {"title": title})
        if status not in (200, 201) or not isinstance(payload, dict):
            raise RuntimeError(f"session create failed (status {status})")
        return (payload.get("data") or {}).get("id", "")

    def remove_session(self, session_id: str) -> None:
        status, _ = self._call("DELETE", f"/api/session/{session_id}")
        if status not in (200, 204):
            raise RuntimeError(f"session remove failed (status {status})")

    def move_session(self, session_id: str, directory: Path) -> None:
        status, _ = self._call(
            "POST", f"/api/session/{session_id}/move", {"directory": str(directory)}
        )
        if status not in (200, 204):
            raise RuntimeError(f"session move failed (status {status})")

    def open_session(
        self,
        title: str,
        directory: Path | str,
        model: str,
        text: str,
        instructions: str | None = None,
    ) -> str:
        """Create a session, give it its rules and first message; return its id.

        Returns at once: the prompt is admitted and scheduled, not awaited.
        `model` is `<providerID>/<modelID>[#<variant>]`. When `instructions` is
        given it is attached as the durable entry `retinue-rules` before the
        prompt, so the first turn already reads it.

        Raises:
            RuntimeError: a step failed; the message names it and its status.
                A session created before the failure is removed (best effort).
        """
        body = {
            "title": title,
            "location": {"directory": str(directory)},
            "model": split_model(model),
        }
        status, payload = self._call("POST", "/api/session", body)
        data = payload.get("data") if isinstance(payload, dict) else None
        session_id = data.get("id") if isinstance(data, dict) else None
        if status not in (200, 201) or not session_id:
            raise RuntimeError(f"session create failed (status {status})")
        steps = []
        if instructions is not None:
            path = (
                f"/api/experimental/session/{session_id}"
                f"/instructions/entries/{INSTRUCTIONS_KEY}"
            )
            steps.append(("instructions", "PUT", path, {"value": instructions}))
        steps.append(
            ("prompt", "POST", f"/api/session/{session_id}/prompt", {"text": text})
        )
        for step, method, path, step_body in steps:
            status, _ = self._call(method, path, step_body)
            if status not in (200, 201, 204):
                try:
                    self.remove_session(session_id)
                    after = f"session {session_id} removed"
                except RuntimeError:
                    after = f"session {session_id} could not be removed"
                raise RuntimeError(f"session {step} failed (status {status}); {after}")
        return session_id

    def rename_session(self, session_id: str, title: str) -> None:
        # The server's `session.update` route (PATCH); only the title changes.
        status, _ = self._call("PATCH", f"/api/session/{session_id}", {"title": title})
        if status not in (200, 204):
            raise RuntimeError(f"session rename failed (status {status})")


# --[ 4. ensure and health ]---------------------------------------------------
#
# Ensure owns "exactly one orchestrator session"; health owns "the server
# still answers" and leaves a record the doctor can read without the secret.


def orchestrator_label() -> tuple[str, Path]:
    loaded = instance.current()
    agent_id = loaded.data["orchestrator"]["id"]
    return cast.session_label(loaded, agent_id), Path(loaded.home)


def pick_orchestrator(sessions: list[dict], label: str) -> dict | None:
    """The orchestrator's session among those wearing the label.

    Newest wins: the start-time ensure creates one, and the operator may later
    open or rename his own. Adopting the newest keeps the session in use, where
    the oldest would keep adopting an empty spare forever.
    """
    matches = [s for s in sessions if str(s.get("title", "")).startswith(label)]
    return max(matches, key=lambda s: str(s.get("id", ""))) if matches else None


def server_client() -> "ServerClient | None":
    """A client for the installed server, or None when there is none."""
    unit = UNIT_DIR / UNIT_NAME
    if not unit.exists():
        return None
    address, port = parse_unit_address(unit.read_text())
    return ServerClient(address, port, read_password(env_file()))


def server_url() -> str | None:
    """The installed server's base URL, or None.

    Read from the unit, like server_client: the unit is the one source.
    """
    unit = UNIT_DIR / UNIT_NAME
    if not unit.exists():
        return None
    address, port = parse_unit_address(unit.read_text())
    return f"http://{address}:{port}"


# --[ 3b. persona titles ]-----------------------------------------------------
#
# A live title is display only. These helpers rewrite the lead of a title that
# carries a persona label, in an org that did not opt in, to the roster id. The
# id comes from the session's folder, never from the title (ledger-identity-
# hygiene D1, D5).


def _label_lead(title: str, roster_ids: set, opted: set) -> tuple[str, str, str] | None:
    """(label, colon, rest) when the title leads with a persona-looking label
    that is not a roster id and whose org did not opt in; else None."""
    prefix, colon, rest = title.partition(":")
    if not colon or "@" not in prefix or prefix in roster_ids:
        return None
    if prefix.partition("@")[2] in opted:
        return None
    return prefix, colon, rest


def roster_title(title: str, agent: str, roster_ids: set, opted: set) -> str | None:
    """The title with its persona label replaced by the roster id `agent`, or
    None when no change is due: no label, an org that may lead with a persona,
    no agent, or a label from another org than the agent's own."""
    if not agent:
        return None
    lead = _label_lead(title, roster_ids, opted)
    if lead is None or lead[0].partition("@")[2] != agent.partition("@")[2]:
        return None
    _, colon, rest = lead
    return f"{agent}{colon}{rest}"


def persona_title_renames(
    agents: dict,
    opted: set,
    sessions: list[dict],
    agent_for_folder=None,
) -> tuple[list[tuple[str, str]], int]:
    """(session id, new title) for each live session to rename, and how many
    persona-titled sessions name no roster agent in their folder (left alone).

    `agents` is the roster's `agents` map and `opted` the orgs that may lead
    with a persona. `agent_for_folder(folder) -> roster id or ""` defaults to the
    roster home rule (`agent_match.agent_from_folder`).

    Idempotent: a renamed title leads with the roster id and is no longer a
    label, so a second pass finds nothing.
    """
    if agent_for_folder is None:

        def agent_for_folder(folder: str) -> str:
            found = agent_from_folder(Path(folder), agents) if folder else None
            return found or ""

    roster_ids = set(agents)
    renames, unplaced = [], 0
    for session in sessions:
        title = str(session.get("title") or "")
        if _label_lead(title, roster_ids, opted) is None:
            continue
        folder = str((session.get("location") or {}).get("directory") or "")
        new = roster_title(title, agent_for_folder(folder), roster_ids, opted)
        if new is None:
            unplaced += 1
            continue
        renames.append((str(session.get("id") or ""), new))
    return renames, unplaced


def ensure(
    client: ServerClient, label: str, home: Path, wait_seconds: float = 0
) -> str:
    """Return the existing orchestrator session id, creating one if needed."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            sessions = client.list_sessions()
            break
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)
    found = pick_orchestrator(sessions, label)
    if found is not None:
        return str(found["id"])
    session_id = client.create_session(label)
    client.move_session(session_id, home)
    return session_id


def parse_unit_address(
    unit_text: str, default_host: str = "127.0.0.1", default_port: int = DEFAULT_PORT
) -> tuple[str, int]:
    """Read the address the unit serves on from its ExecStart line.

    The unit is the single source of the address: the health task runs from the
    same file, so it never has to guess or duplicate the setting.
    """
    for line in unit_text.splitlines():
        if not line.startswith("ExecStart="):
            continue
        tokens = line.split()
        host, port = default_host, default_port
        for index, token in enumerate(tokens):
            if token == "--hostname" and index + 1 < len(tokens):
                host = tokens[index + 1]
            elif token == "--port" and index + 1 < len(tokens):
                port = int(tokens[index + 1])
        return host, port
    return default_host, default_port


def parse_unit_binary(unit_text: str) -> tuple[str, str]:
    """Return (pinned version, binary path) from the unit's ExecStart.

    The pin is the version directory the binary lives under, so the unit text
    stays the single source and no second version string drifts beside it.
    """
    for line in unit_text.splitlines():
        if not line.startswith("ExecStart="):
            continue
        tokens = line.split()
        for index, token in enumerate(tokens):
            if token == "--opencode-bin" and index + 1 < len(tokens):
                binary = tokens[index + 1]
                name = Path(binary).parent.parent.name
                # Only a version-shaped directory is a pin; a plain install
                # path says nothing about what is running.
                pinned = name if name[:1].isdigit() else ""
                return pinned, binary
    return "", ""


def write_state(
    state_file: Path, session: dict | None, address: str, ok: bool, failures: int = 0
) -> dict:
    state = {
        "session": (session or {}).get("id", ""),
        "title": (session or {}).get("title", ""),
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "address": address,
        "ok": ok,
        "failures": failures,
    }
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state, indent=2) + "\n")
    return state


def read_state(state_file: Path) -> dict:
    if not state_file.exists():
        return {}
    try:
        return json.loads(state_file.read_text())
    except ValueError:
        return {}


def health(
    client_factory,
    *,
    label: str,
    address: str,
    state_file: Path,
    restart,
    home: Path | None = None,
    previous_failures: int = 0,
) -> tuple[bool, int]:
    """One health tick. Returns (ok, failures so far).

    It also re-establishes the orchestrator session when it is gone: the
    start-time ensure is a convenience, this is the guarantee. A boot that
    was too slow for ExecStartPost is fixed on the next tick instead of
    needing the operator.
    """
    try:
        client = client_factory()
        sessions = client.list_sessions()
    except (RuntimeError, OSError, ValueError):
        failures = previous_failures + 1
        if failures >= RESTART_AFTER_FAILURES:
            restart()
            failures = 0
        write_state(state_file, None, address, ok=False, failures=failures)
        return False, failures
    found = pick_orchestrator(sessions, label)
    if found is None and home is not None:
        session_id = client.create_session(label)
        client.move_session(session_id, home)
        found = {"id": session_id, "title": label}
    write_state(state_file, found, address, ok=True)
    return True, 0


# --[ 5. install ]-------------------------------------------------------------


def install(
    *,
    root: Path = DEFAULT_ACCOUNTS_ROOT,
    hostname: str | None = None,
    opencode_bin: str | None = None,
    port: int = DEFAULT_PORT,
    unit_dir: Path = UNIT_DIR,
    python: str = sys.executable,
    service: Path | None = None,
    serve: Path | None = None,
    password: str | None = None,
    runner=None,
) -> dict:
    """Write the units and the env file, then enable them. Idempotent."""
    here = Path(__file__).resolve().parent
    service = service or here / "oc_service.py"
    serve = serve or here / "oc_serve.py"
    current = instance.current()
    # The unit must carry an absolute path: a bare name only works if the user
    # manager's PATH happens to find it, and that is the gap this closes.
    opencode_bin = opencode_bin or str(instance.require_opencode_bin(current))
    hostname = hostname or tailscale_ipv4(runner or subprocess.run)

    account = server_account(root)
    config_file = account / "config" / "opencode.json"
    env_path = env_file(root)
    # Re-rendering the units must not require the secret a second time: an
    # env file already on disk is the answer, and the operator types it once.
    if password is None and not env_path.exists():
        password = getpass.getpass("Server password: ")
    env_created = write_env_file(env_path, password) if password is not None else False

    unit_text = render_unit(
        python=python,
        serve=str(serve),
        service=str(service),
        hostname=hostname,
        port=port,
        opencode_bin=opencode_bin,
        env_file=env_path,
        config_file=config_file,
        home=current.home,
        path=unit_path(python, Path.home()),
    )
    health_service, health_timer = render_health_units(
        python=python, service=str(service), env_file=env_path, config_file=config_file
    )
    spend_service, spend_timer = render_spend_units(
        python=python, spend=str(here / "session_spend.py")
    )
    changed = {
        UNIT_NAME: write_if_changed(unit_dir / UNIT_NAME, unit_text),
        HEALTH_UNIT: write_if_changed(unit_dir / HEALTH_UNIT, health_service),
        HEALTH_TIMER: write_if_changed(unit_dir / HEALTH_TIMER, health_timer),
        SPEND_UNIT: write_if_changed(unit_dir / SPEND_UNIT, spend_service),
        SPEND_TIMER: write_if_changed(unit_dir / SPEND_TIMER, spend_timer),
    }
    run = runner or subprocess.run
    run(["systemctl", "--user", "daemon-reload"], check=False)
    # --no-block: the unit's ExecStartPost waits for a session, and a terminal
    # that hangs on the install teaches the operator to avoid the tool.
    run(
        ["systemctl", "--user", "enable", "--now", "--no-block", UNIT_NAME], check=False
    )
    run(
        ["systemctl", "--user", "enable", "--now", "--no-block", HEALTH_TIMER],
        check=False,
    )
    return {"env_created": env_created, "units": changed, "hostname": hostname}


# --[ 6. main ]----------------------------------------------------------------


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p_install = sub.add_parser("install")
    p_install.add_argument("--hostname")
    p_install.add_argument("--opencode-bin")
    p_install.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_ensure = sub.add_parser("ensure")
    p_ensure.add_argument("--wait", type=float, default=0)
    sub.add_parser("health")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    args = _parse(argv)
    if args.action == "install":
        try:
            result = install(
                hostname=args.hostname, opencode_bin=args.opencode_bin, port=args.port
            )
        except instance.InstanceError as exc:
            logger.error("%s", exc)
            return 1
        print(json.dumps(result, indent=2))
        return 0

    password = read_password(env_file())
    unit_path = UNIT_DIR / UNIT_NAME
    unit_text = unit_path.read_text() if unit_path.exists() else ""
    address, port = parse_unit_address(unit_text)
    label, home = orchestrator_label()

    if args.action == "ensure":
        client = ServerClient(address, port, password)
        session_id = ensure(client, label, home, wait_seconds=args.wait)
        print(session_id)
        return 0

    state_file = STATE_FILE
    previous = int(read_state(state_file).get("failures", 0) or 0)

    def restart() -> None:
        logger.warning("server is not answering; restarting %s", UNIT_NAME)
        subprocess.run(["systemctl", "--user", "restart", UNIT_NAME], check=False)

    ok, failures = health(
        lambda: ServerClient(address, port, password),
        label=label,
        address=f"{address}:{port}",
        state_file=state_file,
        restart=restart,
        home=home,
        previous_failures=previous,
    )
    print("ok" if ok else f"unhealthy (failures {failures})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
