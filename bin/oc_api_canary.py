# ----------------------------------------------------------------------------
#  FILE     oc_api_canary.py
#  PURPOSE  Do the engine's own HTTP calls still work on an OpenCode version.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      The gate and queue canaries only use `opencode run`. Opening,
#           moving and reading sessions goes over the server's HTTP API, which
#           a new version can change.
#  READ     A throwaway server on loopback, in a temporary HOME, with its own
#           random password, answered by the gate's canary stub. The live
#           server and its state are not touched.
#  GOTCHA   Run it from the operator's shell: the gate refuses sessions that
#           set a server password.
# ----------------------------------------------------------------------------
"""Run the engine's HTTP clients against a throwaway OpenCode server.

Usage:
    python3 bin/oc_api_canary.py --opencode-bin /path/to/opencode
"""

import argparse
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import oc_serve
import oc_service
import opencode_gate
import opencode_sessions

LOOPBACK = "127.0.0.1"
TIMEOUT_SECONDS = 20
READY_TRIES = 100


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((LOOPBACK, 0))
        return sock.getsockname()[1]


def _step(name, call, failed: list):
    try:
        print(f"ok   {name}: {str(call())[:90]}")
    except Exception as exc:  # noqa: BLE001 - report every step, stop at none
        print(f"FAIL {name}: {type(exc).__name__}: {str(exc)[:160]}")
        failed.append(name)


def _answered(client, session_id) -> bool:
    for _ in range(READY_TRIES):
        _, payload = client._call("GET", f"/api/session/{session_id}/message")
        if "canary: done" in str(payload):
            return True
        time.sleep(0.2)
    raise RuntimeError("no assistant answer")


def _steps(client, reader, repo: Path, other: Path, failed: list) -> None:
    made = {}

    def open_session():
        made["id"] = client.open_session(
            "probe", repo, opencode_gate.canary_model(), "hello", "be brief"
        )
        return made["id"]

    _step("open (create, instructions, prompt)", open_session, failed)
    if "id" not in made:
        return
    session = made["id"]
    _step("assistant answered", lambda: _answered(client, session), failed)
    _step("rename", lambda: client.rename_session(session, "renamed"), failed)
    _step("move", lambda: client.move_session(session, other), failed)
    _step("list", lambda: len(client.list_sessions()), failed)
    _step("paged list", lambda: len(reader.list_sessions()), failed)
    _step("running", reader.running, failed)
    _step("pending permissions", lambda: reader.prompts([repo]), failed)
    _step("remove", lambda: client.remove_session(session), failed)


def run(opencode_bin: str) -> list:
    """Return the names of the steps that failed (empty when all passed)."""
    server, model_port = opencode_gate.stub().start_in_thread()
    root = Path(tempfile.mkdtemp(prefix="opencode-api-canary-"))
    failed: list = []
    proc = None
    try:
        repo, env = opencode_gate._build_world(
            root, model_port, opencode_gate.DEFAULT_PLUGIN_DIR
        )
        other = root / "other"
        other.mkdir()
        password, port = secrets.token_hex(16), _free_port()
        env[oc_serve.PASSWORD_ENV] = password
        proc = subprocess.Popen(
            oc_serve.server_command(opencode_bin, LOOPBACK, port),
            cwd=repo,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        client = oc_service.ServerClient(LOOPBACK, port, password, TIMEOUT_SECONDS)
        reader = opencode_sessions.Client(LOOPBACK, port, password, TIMEOUT_SECONDS)
        for _ in range(READY_TRIES):
            if client._call("GET", "/api/session")[0]:
                break
            time.sleep(0.2)
        _steps(client, reader, repo, other, failed)
    finally:
        if proc is not None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        server.shutdown()
        server.server_close()
        shutil.rmtree(root, ignore_errors=True)
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Does the server API still work?")
    parser.add_argument("--opencode-bin", required=True)
    args = parser.parse_args(argv)
    failed = run(args.opencode_bin)
    print("API ok" if not failed else f"API broken: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
