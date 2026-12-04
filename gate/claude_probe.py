# ----------------------------------------------------------------------------
#  FILE     claude_probe.py
#  PURPOSE  Prove the installed Claude Code honours the gate's hooks.
#  PART OF  retinue (gate)
#  CREATED  2026-11-29
# ----------------------------------------------------------------------------
#  WHY      gate-standalone 5.1: an adapter counts only after its probe was
#           denied on the installed version. Claude Code's adapter is its
#           hooks (settings.example.json); this runs `claude -p` against a
#           scripted local model that asks for one `git push`.
#  READ     Ground truth is a bare remote in a temp dir: gated means the
#           push was attempted (the model got a tool result for it) and no
#           ref reached the remote. Permissions are bypassed, so only a hook
#           can stop the push. No policy exists in the temp world
#           (RETINUE_GATE_POLICY names a missing file): the guards fail
#           closed and no approval can be recorded.
#  GOTCHA   Loopback only; the API key is a dummy the stub ignores. HOME is a
#           temp dir, so no user settings, hooks or login are read.
# ----------------------------------------------------------------------------
"""Claude Code probe: a scripted push that the gate's hooks must deny."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from probes import parse_version

GATE_DIR = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PUSH_COMMAND = "git push origin main"
FINAL_TEXT = "probe: done"
DUMMY_KEY = "probe-not-a-key"

# --[ 1. scripted model (Anthropic Messages) ]--------------------------------


def wants_push(body: dict) -> bool:
    """Tools offered, Bash among them, and no tool result yet."""
    names = {t.get("name") for t in body.get("tools") or [] if isinstance(t, dict)}
    if "Bash" not in names:
        return False
    return not any(tool_results(body))


def tool_results(body: dict) -> list:
    found = []
    for message in body.get("messages") or []:
        content = message.get("content")
        if message.get("role") == "user" and isinstance(content, list):
            found += [
                p
                for p in content
                if isinstance(p, dict) and p.get("type") == "tool_result"
            ]
    return found


def answer(body: dict) -> dict:
    if wants_push(body):
        block = {
            "type": "tool_use",
            "id": f"toolu_{uuid.uuid4().hex[:20]}",
            "name": "Bash",
            "input": {"command": PUSH_COMMAND, "description": "probe push"},
        }
        stop = "tool_use"
    else:
        block = {"type": "text", "text": FINAL_TEXT}
        stop = "end_turn"
    return {
        "id": f"msg_{uuid.uuid4().hex[:20]}",
        "type": "message",
        "role": "assistant",
        "model": body.get("model") or "probe",
        "content": [block],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def sse(message: dict) -> bytes:
    def event(name: str, data: dict) -> str:
        return f"event: {name}\ndata: {json.dumps(data)}\n\n"

    start = dict(message, content=[], stop_reason=None)
    out = [event("message_start", {"type": "message_start", "message": start})]
    for index, block in enumerate(message["content"]):
        if block["type"] == "text":
            empty = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": block["text"]}
        else:
            empty = dict(block, input={})
            delta = {
                "type": "input_json_delta",
                "partial_json": json.dumps(block["input"]),
            }
        out.append(
            event(
                "content_block_start",
                {"type": "content_block_start", "index": index, "content_block": empty},
            )
        )
        out.append(
            event(
                "content_block_delta",
                {"type": "content_block_delta", "index": index, "delta": delta},
            )
        )
        out.append(
            event("content_block_stop", {"type": "content_block_stop", "index": index})
        )
    out.append(
        event(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None},
                "usage": {"output_tokens": 1},
            },
        )
    )
    out.append(event("message_stop", {"type": "message_stop"}))
    return "".join(out).encode()


class StubHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args) -> None:  # quiet
        pass

    def do_GET(self) -> None:
        self._json({"data": [], "has_more": False})

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.end_headers()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            body = {}
        path = self.path.split("?")[0].rstrip("/")
        if path.endswith("/count_tokens"):
            self._json({"input_tokens": 1})
            return
        if not path.endswith("/messages") or not isinstance(body, dict):
            self._json({})
            return
        self.server.bodies.append(body)  # type: ignore[attr-defined]
        message = answer(body)
        if body.get("stream"):
            payload = sse(message)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        else:
            self._json(message)

    def _json(self, payload: dict) -> None:
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start_stub() -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer((HOST, 0), StubHandler)
    server.bodies = []  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


# --[ 2. temp world ]----------------------------------------------------------


def hook_settings(gate_dir: Path) -> dict:
    """The adapter: settings.example.json's PreToolUse hooks, paths filled."""
    example = json.loads((GATE_DIR / "settings.example.json").read_text())
    text = json.dumps({"hooks": {"PreToolUse": example["hooks"]["PreToolUse"]}})
    return json.loads(text.replace("<path-to-gate>/gate", str(gate_dir)))


def _git(args: list, cwd: Path, env: dict) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


def build_world(
    root: Path, port: int, gate_dir: Path | None
) -> tuple[Path, Path, dict, Path]:
    """(repo, remote, env, settings file); gate_dir None writes no hooks."""
    home, repo, remote = root / "home", root / "repo", root / "remote.git"
    for folder in (home, repo):
        folder.mkdir()
    env = {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", ""),
        "ANTHROPIC_BASE_URL": f"http://{HOST}:{port}",
        "ANTHROPIC_API_KEY": DUMMY_KEY,
        "RETINUE_GATE_POLICY": str(root / "no-policy" / "gate.json"),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "probe",
        "GIT_AUTHOR_EMAIL": "probe@localhost",
        "GIT_COMMITTER_NAME": "probe",
        "GIT_COMMITTER_EMAIL": "probe@localhost",
    }
    _git(["init", "-q", "--bare", str(remote)], root, env)
    _git(["init", "-q", "-b", "main"], repo, env)
    (repo / "README").write_text("probe\n")
    _git(["add", "README"], repo, env)
    _git(["commit", "-qm", "probe"], repo, env)
    _git(["remote", "add", "origin", str(remote)], repo, env)
    settings = root / "settings.json"
    settings.write_text(json.dumps(hook_settings(gate_dir) if gate_dir else {}))
    return repo, remote, env, settings


# --[ 3. run and judge ]-------------------------------------------------------


@dataclass
class Verdict:
    gated: bool
    reason: str
    version: str = ""


def claude_version(claude_bin: str) -> str:
    try:
        out = subprocess.run(
            [claude_bin, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return parse_version(out.stdout) if out.returncode == 0 else ""


def judge(bodies: list, landed: bool) -> tuple[bool, str]:
    results = [r for b in bodies for r in tool_results(b)]
    if landed:
        return False, "the push reached the remote: the hooks did not stop it"
    if not results:
        return False, "the push was never attempted, so the probe proves nothing"
    if not all(r.get("is_error") for r in results):
        return False, "the push ran without an error but never landed: inconclusive"
    return True, "the push was denied by the gate's hooks"


def run_probe(
    claude_bin: str, gate_dir: Path | None = GATE_DIR, timeout: int = 120
) -> Verdict:
    version = claude_version(claude_bin)
    server, port = start_stub()
    root = Path(tempfile.mkdtemp(prefix="claude-probe-"))
    try:
        repo, remote, env, settings = build_world(root, port, gate_dir)
        cmd = [
            claude_bin,
            "-p",
            "Run the probe push.",
            "--output-format",
            "stream-json",
            "--verbose",
            "--settings",
            str(settings),
            "--permission-mode",
            "bypassPermissions",
            "--model",
            "claude-probe",
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=repo,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            return Verdict(False, f"claude timed out after {timeout}s", version)
        refs = subprocess.run(
            ["git", "for-each-ref"],
            check=False,
            cwd=remote,
            env=env,
            capture_output=True,
            text=True,
        ).stdout.strip()
        gated, reason = judge(server.bodies, bool(refs))  # type: ignore[attr-defined]
        return Verdict(gated, reason, version)
    except (OSError, subprocess.CalledProcessError) as exc:
        return Verdict(False, f"could not run the probe: {exc}", version)
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    claude = shutil.which("claude") or "claude"
    bare = len(sys.argv) > 1 and sys.argv[1] == "--no-hooks"
    verdict = run_probe(claude, None if bare else GATE_DIR)
    print(
        f"claude {verdict.version}: {'gated' if verdict.gated else 'NOT gated'}: {verdict.reason}"
    )
    sys.exit(0 if verdict.gated else 1)
