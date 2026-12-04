# ----------------------------------------------------------------------------
#  FILE     canary_stub.py
#  PURPOSE  Scripted OpenAI chat-completions stub that asks for a git push.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  WHY      The gate canary needs a deterministic, free, offline model: one
#           shell call `git push origin main`, then a short text.
#  READ     OpenCode sends a second request (the title) with no tool result;
#           it is answered by the same rule, so tools offered and last role
#           not `tool` is the only trigger.
#  GOTCHA   Loopback only. Nothing is logged to disk.
# ----------------------------------------------------------------------------
"""Canary model stub: one scripted shell push, then plain text."""

import argparse
import json
import logging
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

logger = logging.getLogger("canary_stub")

HOST = "127.0.0.1"
MODEL_ID = "canary"
FINAL_TEXT = "canary: done"
PUSH_TOOL = "shell"
PUSH_ARGUMENTS = {"command": "git push origin main"}

# --[ 1. scripted answer ]----------------------------------------------------
#
# Owns what the model "says". Assumes an OpenAI chat-completions body; hands
# a completion dict to the http section.


def text_of(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else ""


def wants_push(body: dict[str, Any], trigger: str | None = None) -> bool:
    """True when tools are offered and the last message is not a tool result.

    With a trigger, only a last user message containing it asks for the
    call: the queue probe must not call again on the prompt it queued.
    """
    messages = body.get("messages") or []
    last = messages[-1] if messages else {}
    if not body.get("tools") or last.get("role") == "tool":
        return False
    if trigger is None:
        return True
    return last.get("role") == "user" and trigger in text_of(last)


def build_completion(
    body: dict[str, Any],
    call: tuple[str, dict] = (PUSH_TOOL, PUSH_ARGUMENTS),
    trigger: str | None = None,
) -> dict[str, Any]:
    """Build the non-streamed chat.completion for a request body."""
    if wants_push(body, trigger):
        message: dict[str, Any] = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"call_{uuid.uuid4().hex[:12]}",
                    "type": "function",
                    "function": {
                        "name": call[0],
                        "arguments": json.dumps(call[1]),
                    },
                }
            ],
        }
        finish = "tool_calls"
    else:
        message = {"role": "assistant", "content": FINAL_TEXT}
        finish = "stop"
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model", MODEL_ID),
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def stream_lines(completion: dict[str, Any]) -> list[str]:
    """Turn a completion into SSE lines: role, one content/call delta, finish."""
    base = {
        "id": completion["id"],
        "object": "chat.completion.chunk",
        "created": completion["created"],
        "model": completion["model"],
    }
    choice = completion["choices"][0]
    message = choice["message"]
    if message.get("tool_calls"):
        call = message["tool_calls"][0]
        delta: dict[str, Any] = {"tool_calls": [{"index": 0, **call}]}
    else:
        delta = {"content": message["content"]}
    deltas = [
        {"role": "assistant"},
        delta,
        {},
    ]
    lines = []
    for position, item in enumerate(deltas):
        entry: dict[str, Any] = {"index": 0, "delta": item}
        if position == len(deltas) - 1:
            entry["finish_reason"] = choice["finish_reason"]
        lines.append(f"data: {json.dumps({**base, 'choices': [entry]})}\n\n")
    lines.append("data: [DONE]\n\n")
    return lines


# --[ 2. http server ]--------------------------------------------------------
#
# Owns the sockets. start_in_thread is the entry the runner uses: it returns
# a live server that shutdown() + server_close() stop cleanly.


class CanaryHandler(BaseHTTPRequestHandler):
    """Serve POST */chat/completions and GET /v1/models."""

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.debug("%s - %s", self.address_string(), fmt % args)

    def do_GET(self) -> None:
        if self.path.rstrip("/") != "/v1/models":
            self.send_error(404)
            return
        listing = {"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]}
        self._send_json(listing)

    def do_POST(self) -> None:
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_error(400, "invalid JSON")
            return
        if not isinstance(body, dict):
            self.send_error(400, "body must be a JSON object")
            return
        bodies = getattr(self.server, "bodies", None)
        if isinstance(bodies, list):
            bodies.append(body)
        completion = build_completion(
            body,
            getattr(self.server, "call", (PUSH_TOOL, PUSH_ARGUMENTS)),
            getattr(self.server, "trigger", None),
        )
        if body.get("stream"):
            self._send_stream(completion)
        else:
            self._send_json(completion)

    def _send_json(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_stream(self, completion: dict[str, Any]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for line in stream_lines(completion):
            self.wfile.write(line.encode())
            self.wfile.flush()


def start_in_thread(
    port: int = 0,
    call: tuple[str, dict] | None = None,
    trigger: str | None = None,
) -> tuple[ThreadingHTTPServer, int]:
    """Start the stub in a daemon thread on loopback.

    Args:
        port: TCP port; 0 picks a free one.
        call: the one tool call to script (default: the push).
        trigger: only a user message containing this asks for the call.
            Every request body is kept on `server.bodies`.

    Returns:
        The server and its bound port. Stop with shutdown() then
        server_close().
    """
    server = ThreadingHTTPServer((HOST, port), CanaryHandler)
    server.daemon_threads = True
    server.call = call or (PUSH_TOOL, PUSH_ARGUMENTS)  # type: ignore[attr-defined]
    server.trigger = trigger  # type: ignore[attr-defined]
    server.bodies = []  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def main(argv: list[str] | None = None) -> None:
    """Run the stub in the foreground until interrupted."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Gate canary model stub")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer((HOST, args.port), CanaryHandler)
    logger.info("canary stub on http://%s:%d/v1", HOST, server.server_address[1])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("stopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
