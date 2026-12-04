# ----------------------------------------------------------------------------
#  FILE     test_provider_health.py
#  PURPOSE  Prove the pre-flight probe: up, loading, down, no record, cache.
#  PART OF  retinue
#  CREATED  2026-11-27
# ----------------------------------------------------------------------------
#  READ     A stub HTTP server on loopback plays the model server; a port
#           bound then closed plays a stopped one.
# ----------------------------------------------------------------------------

import json
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import provider_health


@pytest.fixture(autouse=True)
def fresh_cache():
    provider_health.clear_cache()
    yield
    provider_health.clear_cache()


@pytest.fixture
def stub():
    state = {"body": {"status": "ok", "maintenance": "serving"}, "code": 200, "hits": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["hits"] += 1
            payload = json.dumps(state["body"]).encode()
            self.send_response(state["code"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["url"] = f"http://127.0.0.1:{server.server_port}/health"
    yield state
    server.shutdown()
    server.server_close()


def dead_url() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}/health"


def roster(url: str, ready: dict | None = None) -> dict:
    health = {"url": url}
    if ready is not None:
        health["ready"] = ready
    return {"providers": {"local": {"health": health}, "free": {}}}


READY = {"maintenance": "serving"}


def test_a_serving_server_is_up(stub):
    assert provider_health.health_refusal(roster(stub["url"], READY), "local") is None


def test_a_loading_server_is_skipped_with_its_state(stub):
    stub["body"] = {"status": "ok", "maintenance": "loading"}
    why = provider_health.health_refusal(roster(stub["url"], READY), "local")
    assert why and "local health check failed" in why and "loading" in why


def test_a_stopped_server_is_skipped():
    why = provider_health.health_refusal(roster(dead_url(), READY), "local")
    assert why and why.startswith("local health check failed")


def test_an_error_status_is_skipped(stub):
    stub["code"] = 503
    why = provider_health.health_refusal(roster(stub["url"], READY), "local")
    assert why and "503" in why


def test_without_ready_keys_any_2xx_is_up(stub):
    stub["body"] = {"anything": 1}
    assert provider_health.health_refusal(roster(stub["url"]), "local") is None


def test_a_provider_without_a_health_record_is_up():
    assert provider_health.health_refusal(roster(dead_url()), "free") is None
    assert provider_health.health_refusal({}, "deepseek") is None


def test_one_probe_per_url_per_process(stub):
    loaded = roster(stub["url"], READY)
    for _ in range(3):
        provider_health.health_refusal(loaded, "local")
    assert stub["hits"] == 1


def test_with_health_vetoes_before_the_budget():
    calls = []

    def budget(provider, model):
        calls.append(provider)

    check = provider_health.with_health(roster(dead_url(), READY), budget)
    assert "health check failed" in check("local", "local/gpt-oss-20b")
    assert check("free", "opencode/x") is None
    assert calls == ["free"]
