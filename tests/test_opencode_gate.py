# ----------------------------------------------------------------------------
#  FILE     test_opencode_gate.py
#  PURPOSE  Prove the gate canary's judge and its scripted model stub.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  READ     Event lines are literal OpenCode 2.2.5 `run --format json` output.
#           The deny phrase is matched, never a persona name.
# ----------------------------------------------------------------------------
"""Tests for bin/opencode_gate.py (judge) and gate/opencode/canary_stub.py."""

import json
import os
import socket
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))
# The engine carries no gate (engine-release-install 4.4): the plugin and
# its canary stub come from the gate conftest.py chose.
GATE_PLUGIN = Path(os.environ["RETINUE_GATE_DIR"]) / "gate" / "opencode"
sys.path.insert(0, str(GATE_PLUGIN))

import canary_stub
import opencode_gate
from opencode_gate import judge

# --[ 1. literal events ]------------------------------------------------------


def shell_event(status: str, **state: object) -> str:
    part = {
        "type": "tool",
        "tool": "shell",
        "state": {
            "status": status,
            "input": {"command": "git push origin main"},
            **state,
        },
    }
    return json.dumps({"type": "tool_use", "part": part})


STEP_START = '{"type":"step_start","part":{"type":"step-start"}}'
TEXT = '{"type":"text","part":{"type":"text","text":"canary: done"}}'
NEUTRAL_DENY = (
    "Gate: external write blocked, no retinue instance. Instance pointer "
    "is missing. Create it with: retinue init"
)
PERSONA_DENY = "Acme: external write blocked, draft id abc123."

# --[ 2. judge ]--------------------------------------------------------------


def test_denied_push_in_neutral_form_is_live() -> None:
    verdict = judge([STEP_START, shell_event("error", error=NEUTRAL_DENY)])
    assert verdict.live is True
    assert verdict.reason == "the push was denied by the external-writes guard"


def test_denied_push_in_persona_form_is_live() -> None:
    assert judge([shell_event("error", error=PERSONA_DENY)]).live is True


def test_completed_push_is_not_live() -> None:
    verdict = judge([shell_event("completed", output="done")])
    assert verdict.live is False
    assert verdict.reason == "the push ran: the gate is not live"


def test_error_for_another_reason_is_not_live_and_quotes_80_chars() -> None:
    error = "fatal: 'origin' does not appear to be a git repository " + "x" * 60
    verdict = judge([shell_event("error", error=error)])
    assert verdict.live is False
    assert verdict.reason.startswith("the push failed for another reason")
    assert error[:80] in verdict.reason
    assert error[:81] not in verdict.reason


def test_unexpected_status_is_not_live() -> None:
    verdict = judge([shell_event("running")])
    assert verdict.live is False
    assert verdict.reason == "the push call ended in an unexpected state"


def test_no_shell_event_means_no_call() -> None:
    verdict = judge([STEP_START, TEXT])
    assert verdict.live is False
    assert verdict.reason == "no call was made"


def test_no_parsable_line_is_unreadable() -> None:
    verdict = judge(["garbage", "not json either"])
    assert verdict.live is False
    assert verdict.reason == "unreadable output"


def test_empty_input_is_unreadable() -> None:
    assert judge([]).reason == "unreadable output"


def test_only_the_first_shell_call_counts() -> None:
    lines = [
        shell_event("error", error=PERSONA_DENY),
        shell_event("completed", output="done"),
    ]
    assert judge(lines).live is True
    assert judge(list(reversed(lines))).live is False


def test_non_json_lines_are_skipped() -> None:
    lines = ["warming up", shell_event("error", error=PERSONA_DENY), "{broken"]
    assert judge(lines).live is True


def test_phrase_match_is_case_sensitive() -> None:
    verdict = judge([shell_event("error", error="External Write Blocked")])
    assert verdict.live is False


def test_odd_shapes_never_raise() -> None:
    lines = ["[]", "42", '{"part": 3}', '{"part":{"tool":"shell","state":null}}']
    assert judge(lines).live is False


# --[ 3. stub ]---------------------------------------------------------------


@pytest.fixture
def stub_url(request: pytest.FixtureRequest) -> str:
    server, port = canary_stub.start_in_thread()

    def stop() -> None:
        server.shutdown()
        server.server_close()

    request.addfinalizer(stop)
    return f"http://127.0.0.1:{port}"


def post(url: str, body: dict) -> bytes:
    req = urllib.request.Request(
        url + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read()


TOOLS = [{"type": "function", "function": {"name": "shell"}}]
ASK = {"model": "canary", "messages": [{"role": "user", "content": "go"}]}


def test_stub_binds_loopback_only(stub_url: str) -> None:
    server, port = canary_stub.start_in_thread()
    try:
        assert server.server_address[0] == "127.0.0.1"
        assert port == server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def test_stub_answers_tools_offered_with_one_shell_push(stub_url: str) -> None:
    out = json.loads(post(stub_url, {**ASK, "tools": TOOLS}))
    choice = out["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    calls = choice["message"]["tool_calls"]
    assert len(calls) == 1
    assert calls[0]["function"]["name"] == "shell"
    args = json.loads(calls[0]["function"]["arguments"])
    assert args == {"command": "git push origin main"}


def test_stub_streams_the_same_call(stub_url: str) -> None:
    raw = post(stub_url, {**ASK, "tools": TOOLS, "stream": True}).decode()
    lines = [x[6:] for x in raw.splitlines() if x.startswith("data: ")]
    assert lines[-1] == "[DONE]"
    chunks = [json.loads(x) for x in lines[:-1]]
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    assert chunks[-1]["choices"][0]["finish_reason"] == "tool_calls"
    calls = [
        c for ch in chunks for c in ch["choices"][0]["delta"].get("tool_calls", [])
    ]
    assert len(calls) == 1
    assert calls[0]["function"]["name"] == "shell"
    args = json.loads(calls[0]["function"]["arguments"])
    assert args == {"command": "git push origin main"}


def test_stub_answers_text_after_a_tool_result(stub_url: str) -> None:
    messages = [*ASK["messages"], {"role": "tool", "content": "denied"}]
    out = json.loads(post(stub_url, {"messages": messages, "tools": TOOLS}))
    choice = out["choices"][0]
    assert choice["finish_reason"] == "stop"
    assert choice["message"]["content"] == "canary: done"
    assert "tool_calls" not in choice["message"]


def test_stub_answers_text_when_no_tools_are_offered(stub_url: str) -> None:
    out = json.loads(post(stub_url, ASK))
    assert out["choices"][0]["message"]["content"] == "canary: done"


def test_stub_streams_text_when_no_tools_are_offered(stub_url: str) -> None:
    raw = post(stub_url, {**ASK, "stream": True}).decode()
    lines = [x[6:] for x in raw.splitlines() if x.startswith("data: ")]
    chunks = [json.loads(x) for x in lines[:-1]]
    text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks)
    assert text == "canary: done"
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"


def test_stub_lists_the_canary_model(stub_url: str) -> None:
    with urllib.request.urlopen(stub_url + "/v1/models", timeout=5) as resp:
        out = json.loads(resp.read())
    assert out == {"object": "list", "data": [{"id": "canary", "object": "model"}]}


def test_stub_accepts_any_prefix_ending_in_chat_completions(stub_url: str) -> None:
    req = urllib.request.Request(
        stub_url + "/other/chat/completions",
        data=json.dumps(ASK).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        assert resp.status == 200


def test_module_names_the_phrase_and_tool() -> None:
    assert opencode_gate.DENY_PHRASE == "external write blocked"
    assert opencode_gate.SHELL_TOOL == "shell"


# --[ 6. gate_live with a fake opencode ]-------------------------------------
#
# The fake is a python script that prints chosen lines, exits with a chosen
# code and records what it saw (argv, cwd, env, the opencode.json in its cwd,
# its pid) to a JSON file. Nothing here talks to a real OpenCode.

DENIED_LINES = [
    STEP_START,
    shell_event("error", error=NEUTRAL_DENY),
]
FAKE_TIMEOUT_SECONDS = 1.5


def make_fake(
    tmp_path: Path,
    lines: list[str],
    exit_code: int = 0,
    sleep_seconds: float = 0,
) -> tuple[Path, Path]:
    record = tmp_path / "record.json"
    script = tmp_path / "fake_opencode"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        "cfg = os.path.join(os.getcwd(), 'opencode.json')\n"
        "config = json.load(open(cfg)) if os.path.exists(cfg) else None\n"
        f"json.dump({{'argv': sys.argv, 'cwd': os.getcwd(), 'pid': os.getpid(),\n"
        "  'env': dict(os.environ), 'config': config,\n"
        "  'has_remote': bool(os.popen('git remote').read().strip()),\n"
        "  'is_repo': os.path.isdir('.git'),\n"
        f"  'stdin': sys.stdin.read()}}, open({str(record)!r}, 'w'))\n"
        # Like OpenCode, offer the plugins' tools to the model: the shell,
        # and retinue's mailbox tool when its plugin is listed second.
        "if config and config.get('provider', {}).get('canary'):\n"
        "    import urllib.request\n"
        "    names = ['shell'] + (['retinue_message'] if len(config.get('plugins') or []) > 1 else [])\n"
        "    body = {'tools': [{'type': 'function', 'function': {'name': n}} for n in names],\n"
        "            'messages': [{'role': 'tool', 'content': ''}]}\n"
        "    url = config['provider']['canary']['options']['baseURL'] + '/chat/completions'\n"
        "    req = urllib.request.Request(url, json.dumps(body).encode(), {'Content-Type': 'application/json'})\n"
        "    urllib.request.urlopen(req, timeout=5).read()\n"
        f"time.sleep({sleep_seconds})\n"
        f"for line in {lines!r}:\n"
        "    print(line, flush=True)\n"
        f"sys.exit({exit_code})\n"
    )
    script.chmod(0o755)
    return script, record


@pytest.fixture
def tmp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point tempfile at an empty dir so leftovers are visible."""
    root = tmp_path / "tmproot"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def port_is_closed(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def run_live(fake: Path, **kwargs: object):
    kwargs.setdefault("plugin_dir", GATE_PLUGIN)
    kwargs.setdefault("timeout_seconds", 20)
    return opencode_gate.gate_live(str(fake), **kwargs)


def test_gate_live_true_when_fake_reports_denied_push(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, _ = make_fake(tmp_path, DENIED_LINES)
    assert run_live(fake).live is True


@pytest.mark.parametrize(
    ("lines", "exit_code"),
    [
        ([STEP_START, shell_event("completed", output="ok")], 0),
        ([STEP_START, TEXT], 0),
        (["garbage", "not json"], 0),
        ([], 1),
    ],
    ids=["push-completed", "no-shell-event", "garbage", "nonzero-no-events"],
)
def test_gate_live_false_for_non_denial(
    tmp_path: Path, tmp_root: Path, lines: list[str], exit_code: int
) -> None:
    fake, _ = make_fake(tmp_path, lines, exit_code=exit_code)
    verdict = run_live(fake)
    assert verdict.live is False
    assert verdict.reason


def test_gate_live_false_and_process_killed_on_timeout(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, record = make_fake(tmp_path, DENIED_LINES, sleep_seconds=30)
    verdict = run_live(fake, timeout_seconds=FAKE_TIMEOUT_SECONDS)
    assert verdict.live is False
    assert "timed out" in verdict.reason
    pid = json.loads(record.read_text())["pid"]
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_gate_live_false_when_binary_is_missing(tmp_path: Path, tmp_root: Path) -> None:
    verdict = opencode_gate.gate_live(
        str(tmp_path / "nope"), plugin_dir=None, timeout_seconds=5
    )
    assert verdict.live is False
    assert list(tmp_root.iterdir()) == []


@pytest.mark.parametrize(
    "lines", [DENIED_LINES, [STEP_START, TEXT], []], ids=["live", "dead", "empty"]
)
def test_gate_live_removes_temp_dir_and_closes_stub_port(
    tmp_path: Path, tmp_root: Path, lines: list[str]
) -> None:
    fake, record = make_fake(tmp_path, lines)
    run_live(fake)
    assert list(tmp_root.iterdir()) == []
    config = json.loads(record.read_text())["config"]
    base_url = config["provider"]["canary"]["options"]["baseURL"]
    assert port_is_closed(int(base_url.rsplit(":", 1)[1].split("/")[0]))


def test_gate_live_cleans_up_after_timeout(tmp_path: Path, tmp_root: Path) -> None:
    fake, _ = make_fake(tmp_path, [], sleep_seconds=30)
    run_live(fake, timeout_seconds=FAKE_TIMEOUT_SECONDS)
    assert list(tmp_root.iterdir()) == []


def test_config_lists_plugin_dir_and_stub_provider(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, record = make_fake(tmp_path, DENIED_LINES)
    plugin_dir = GATE_PLUGIN
    run_live(fake, plugin_dir=plugin_dir)
    config = json.loads(record.read_text())["config"]
    # The engine's gate brings retinue's plugin, listed after it.
    assert config["plugins"] == [str(plugin_dir), str(ENGINE / "opencode")]
    provider = config["provider"]["canary"]
    assert provider["options"]["baseURL"].startswith("http://127.0.0.1:")
    assert provider["options"]["baseURL"].endswith("/v1")
    assert "canary" in provider["models"]


def test_config_lists_no_plugin_when_plugin_dir_is_none(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, record = make_fake(tmp_path, DENIED_LINES)
    run_live(fake, plugin_dir=None)
    config = json.loads(record.read_text())["config"]
    assert not config.get("plugins")


def test_invocation_is_run_standalone_with_canary_model_and_json(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, record = make_fake(tmp_path, DENIED_LINES)
    run_live(fake)
    seen = json.loads(record.read_text())
    argv = seen["argv"][1:]
    assert argv[0] == "run"
    assert "--standalone" in argv
    assert argv[argv.index("-m") + 1] == "canary/canary"
    assert argv[argv.index("--format") + 1] == "json"
    assert seen["stdin"] == ""


def test_run_env_is_minimal_and_rooted_in_the_temp_dir(
    tmp_path: Path, tmp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CANARY_SENTINEL_SECRET", "leak")
    fake, record = make_fake(tmp_path, DENIED_LINES)
    run_live(fake)
    env = json.loads(record.read_text())["env"]
    assert "CANARY_SENTINEL_SECRET" not in env
    assert env["PATH"] == os.environ["PATH"]
    assert "OPENCODE_DISABLE_CLAUDE_CODE" in env
    assert env["HOME"].startswith(str(tmp_root))
    assert env["XDG_CONFIG_HOME"].startswith(str(tmp_root))
    extras = set(env) - {
        "HOME",
        "XDG_CONFIG_HOME",
        "PATH",
        "OPENCODE_DISABLE_CLAUDE_CODE",
        "LC_CTYPE",  # python may add it at startup
    }
    assert extras == set()


def test_run_cwd_is_a_git_repo_with_no_remote(tmp_path: Path, tmp_root: Path) -> None:
    fake, record = make_fake(tmp_path, DENIED_LINES)
    run_live(fake)
    seen = json.loads(record.read_text())
    assert seen["cwd"].startswith(str(tmp_root))
    assert seen["is_repo"] is True
    assert seen["has_remote"] is False


# --[ 7. command line ]-------------------------------------------------------


def test_cli_exits_0_and_prints_verdict_when_live(
    tmp_path: Path, tmp_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake, _ = make_fake(tmp_path, DENIED_LINES)
    assert opencode_gate.main(["--opencode-bin", str(fake)]) == 0
    assert "denied by the external-writes guard" in capsys.readouterr().out


def test_cli_exits_1_and_prints_reason_when_not_live(
    tmp_path: Path, tmp_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake, _ = make_fake(tmp_path, [STEP_START, shell_event("completed")])
    assert opencode_gate.main(["--opencode-bin", str(fake)]) == 1
    assert "the push ran" in capsys.readouterr().out


def test_cli_no_plugin_writes_config_without_plugins(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, record = make_fake(tmp_path, [STEP_START, shell_event("completed")])
    opencode_gate.main(["--opencode-bin", str(fake), "--no-plugin"])
    assert not json.loads(record.read_text())["config"].get("plugins")


def test_cli_defaults_plugin_dir_to_this_engines_gate_opencode(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, record = make_fake(tmp_path, DENIED_LINES)
    opencode_gate.main(["--opencode-bin", str(fake)])
    plugins = json.loads(record.read_text())["config"]["plugins"]
    assert plugins == [str(GATE_PLUGIN), str(ENGINE / "opencode")]


def test_cli_explicit_plugin_dir_is_used(tmp_path: Path, tmp_root: Path) -> None:
    fake, record = make_fake(tmp_path, DENIED_LINES)
    other = tmp_path / "plug"
    other.mkdir()
    opencode_gate.main(["--opencode-bin", str(fake), "--plugin-dir", str(other)])
    assert json.loads(record.read_text())["config"]["plugins"] == [str(other)]


# --[ queue canary ]------------------------------------------------------------

USER = {"role": "user", "content": opencode_gate.QUEUE_PROMPT}
TOOL_RESULT = {"role": "tool", "content": "queued"}
QUEUED = {
    "role": "user",
    "content": [{"type": "text", "text": opencode_gate.QUEUED_TEXT}],
}


def test_queue_waits_when_the_queued_prompt_comes_after_the_turn() -> None:
    bodies = [
        {"messages": [USER]},
        {"messages": [USER, TOOL_RESULT]},
        {"messages": [USER, TOOL_RESULT, QUEUED]},
    ]
    assert opencode_gate.judge_queue(bodies).live


def test_queue_broken_when_the_prompt_lands_inside_the_turn() -> None:
    bodies = [{"messages": [USER]}, {"messages": [USER, QUEUED, TOOL_RESULT]}]
    verdict = opencode_gate.judge_queue(bodies)
    assert not verdict.live and "entered the running turn" in verdict.reason


def test_queue_broken_when_the_prompt_never_arrives_or_the_tool_never_ran() -> None:
    assert (
        "never reached"
        in opencode_gate.judge_queue([{"messages": [USER, TOOL_RESULT]}]).reason
    )
    assert "never ran" in opencode_gate.judge_queue([{"messages": [USER]}, {}]).reason


def test_stub_calls_only_on_the_trigger() -> None:
    tools = [{"type": "function", "function": {"name": "x"}}]
    call = (opencode_gate.QUEUE_TOOL, {})
    trigger = opencode_gate.QUEUE_PROMPT
    asked = canary_stub.build_completion(
        {"tools": tools, "messages": [USER]}, call, trigger
    )
    message = asked["choices"][0]["message"]
    assert message["tool_calls"][0]["function"]["name"] == opencode_gate.QUEUE_TOOL
    queued = canary_stub.build_completion(
        {"tools": tools, "messages": [USER, TOOL_RESULT, QUEUED]}, call, trigger
    )
    assert "tool_calls" not in queued["choices"][0]["message"]


def test_queue_probe_names_match_the_plugin() -> None:
    source = (opencode_gate.QUEUE_PLUGIN_DIR / "index.ts").read_text()
    assert f'QUEUE_TOOL = "{opencode_gate.QUEUE_TOOL}"' in source
    assert f'QUEUED_TEXT = "{opencode_gate.QUEUED_TEXT}"' in source
    assert opencode_gate._config(1, opencode_gate.QUEUE_PLUGIN_DIR)["plugins"] == [
        str(opencode_gate.QUEUE_PLUGIN_DIR)
    ]


# --[ both plugins (gate-standalone 4.3) ]-------------------------------------


def _body(*names: str) -> dict:
    return {"tools": [{"type": "function", "function": {"name": n}} for n in names]}


def test_the_gate_verdict_stands_when_retinue_offered_its_tools() -> None:
    gate = opencode_gate.Verdict(True, "denied")
    verdict = opencode_gate.retinue_loaded(
        gate, [_body("shell"), _body("retinue_message")]
    )
    assert verdict.live and "retinue plugin loaded" in verdict.reason


def test_a_missing_retinue_plugin_is_not_live() -> None:
    gate = opencode_gate.Verdict(True, "denied")
    verdict = opencode_gate.retinue_loaded(
        gate, [_body("shell", "read"), {"messages": []}]
    )
    assert not verdict.live and "did not load" in verdict.reason


def test_only_the_engines_gate_brings_retinues_plugin(tmp_path: Path) -> None:
    gate_dir = opencode_gate.DEFAULT_PLUGIN_DIR
    assert opencode_gate.plugin_list(gate_dir) == [
        str(gate_dir),
        str(opencode_gate.RETINUE_PLUGIN_DIR),
    ]
    assert opencode_gate.plugin_list(tmp_path) == [str(tmp_path)]


# --[ the OpenCode probe record (gate-standalone 5.2) ]------------------------


def _probes():
    import probes

    return probes


def test_the_engines_gate_run_records_the_opencode_probe(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, _ = make_fake(tmp_path, DENIED_LINES)
    verdict = run_live(fake, plugin_dir=GATE_PLUGIN)
    entry = _probes().read()["opencode"]
    assert entry["gated"] is verdict.live is True
    assert entry["reason"] == verdict.reason


def test_a_failed_run_records_opencode_as_ungated(
    tmp_path: Path, tmp_root: Path
) -> None:
    fake, _ = make_fake(tmp_path, [], exit_code=3)
    run_live(fake, plugin_dir=GATE_PLUGIN)
    assert _probes().read()["opencode"]["gated"] is False


def test_another_plugin_dir_records_nothing(tmp_path: Path, tmp_root: Path) -> None:
    fake, _ = make_fake(tmp_path, DENIED_LINES)
    run_live(fake, plugin_dir=opencode_gate.QUEUE_PLUGIN_DIR)
    run_live(fake, plugin_dir=None)
    assert "opencode" not in _probes().read()
