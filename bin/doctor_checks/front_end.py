import shutil
import socket
from pathlib import Path

import front_end

from .core import GREEN, RED, Context, Result

AREA = "front-end"
# Where the operator copies the instance's policy (needs sudo once).
SYSTEM_POLICY = Path("/etc/t3code/policy.json")
# The service's own default; `services/t3code/port` overrides it. It binds
# loopback only (T3CODE_HOST=127.0.0.1); Tailscale Serve fronts it.
SERVICE_HOST = "127.0.0.1"
DEFAULT_PORT = 3773
CONNECT_SECONDS = 2


def service_up(port: int) -> bool:
    try:
        with socket.create_connection((SERVICE_HOST, port), CONNECT_SECONDS):
            return True
    except OSError:
        return False


def service_result(services: Path) -> Result:
    try:
        port = int((services / "port").read_text().strip())
    except (OSError, ValueError):
        port = DEFAULT_PORT
    if service_up(port):
        return Result(AREA, GREEN, f"T3 Code service answers on {SERVICE_HOST}:{port}")
    return Result(
        AREA, RED,
        f"no T3 Code service on {SERVICE_HOST}:{port}: no session can open",
        fix="t3 service install, from a plain terminal",
    )  # fmt: skip


def check_front_end(ctx: Context) -> list:
    """The front-end the instance names: CLI, pin, policy, service.

    Reads files and connects to the service's port; it never runs the
    front-end's CLI.
    """
    chosen = front_end.configured(ctx.loaded.data)
    if chosen is None:
        return [Result(
            AREA, RED, "no front_end in the instance: no session can open",
            fix='set `front_end` to "t3code" in instance.json',
        )]  # fmt: skip
    results = []
    if shutil.which("t3"):
        results.append(Result(AREA, GREEN, "t3 on PATH"))
    else:
        results.append(Result(
            AREA, RED, "front_end is t3code but t3 is not installed: no session can open",
            fix="install the pinned T3 Code CLI from a plain terminal",
        ))  # fmt: skip
    pin = front_end.pinned_version(ctx.home)
    if pin:
        results.append(Result(AREA, GREEN, f"pinned T3 Code {pin}"))
    else:
        results.append(Result(
            AREA, RED, "no services/t3code/version in the instance: no session can open",
            fix="record the pinned version in services/t3code/version",
        ))  # fmt: skip
    results.append(policy_result(ctx.home / "services" / "t3code" / "policy.json"))
    results.append(service_result(ctx.home / "services" / "t3code"))
    return results


def policy_result(instance_policy: Path, system: Path | None = None) -> Result:
    system = system or SYSTEM_POLICY
    if not instance_policy.is_file():
        return Result(
            AREA, RED, f"{instance_policy} is missing",
            fix="restore the instance's T3 Code policy",
        )  # fmt: skip
    try:
        installed = system.read_text()
    except OSError:
        return Result(
            AREA, RED, f"{system} is not installed: telemetry and Connect are not off",
            fix=f"sudo install -D -m 644 {instance_policy} {system}",
        )  # fmt: skip
    if installed.strip() != instance_policy.read_text().strip():
        return Result(
            AREA, RED, f"{system} differs from the instance's policy",
            fix=f"sudo install -D -m 644 {instance_policy} {system}",
        )  # fmt: skip
    return Result(AREA, GREEN, f"{system} matches the instance's policy")
