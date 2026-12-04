# probes.py, claude_probe.py and gate_cli probe/status (gate-standalone
# 5.1, 5.2): a harness is gated only after its probe was denied on the
# installed version. The live Claude Code run is not part of the suite; run
# `python3 gate/gate_cli.py probe claude`.

import json
import sys
import time

import pytest
from gate_helpers import HOOKS_DIR

sys.path.insert(0, str(HOOKS_DIR))
import claude_probe
import gate_cli
import probes


@pytest.fixture
def records(tmp_path, monkeypatch):
    path = tmp_path / "probes.json"
    monkeypatch.setattr(probes, "PROBES_FILE", path)
    return path


# --[ records and verdicts ]---------------------------------------------------


def test_a_record_replaces_only_its_harness(records):
    probes.record("claude", "2.1", True, "denied")
    probes.record("opencode", "2.2", False, "not denied")
    probes.record("claude", "2.2", True, "denied again")
    data = json.loads(records.read_text())
    assert data["claude"]["version"] == "2.2"
    assert data["opencode"]["gated"] is False
    assert not list(records.parent.glob(".probes-*"))


def test_a_corrupt_record_file_reads_as_no_probe(records):
    records.write_text("{nope")
    assert probes.read() == {}


@pytest.mark.parametrize(
    ("entry", "installed", "gated", "says"),
    [
        (None, None, False, "not installed"),
        (None, "2.1", False, "never probed"),
        (
            {"version": "2.0", "gated": True},
            "2.1",
            False,
            "last probe ran on 2.0, installed is 2.1",
        ),
        (
            {"version": "2.1", "gated": False, "reason": "landed"},
            "2.1",
            False,
            "ungated on 2.1: landed",
        ),
        ({"version": "", "gated": True}, "", False, "ungated"),
        ({"version": "2.1", "gated": True, "at": 0}, "2.1", True, "gated on 2.1"),
    ],
)
def test_gated_only_after_a_denied_probe_on_the_installed_version(
    entry, installed, gated, says
):
    found, line = probes.verdict(entry, installed)
    assert found is gated
    assert says in line


def test_report_covers_every_harness_with_an_adapter(records):
    probes.record("claude", "2.1", True, "denied")
    rows = probes.report(version_of=lambda h: {"claude": "2.1", "opencode": None}[h])
    assert [(h, g) for h, g, _ in rows] == [("claude", True), ("opencode", False)]


# --[ gate_cli ]---------------------------------------------------------------


def test_status_names_each_harness_and_the_limits(records, monkeypatch):
    monkeypatch.setattr(probes, "installed_version", lambda h: "9.9")
    probes.record("claude", "9.9", True, "denied")
    lines = []
    gate_cli.status(out=lines.append)
    text = "\n".join(lines)
    assert "harness claude: gated on 9.9" in text
    assert "harness opencode: ungated: 9.9 was never probed" in text
    assert "not a sandbox" in text


def test_probe_claude_records_the_verdict(records, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/bin/claude")
    lines = []
    code = gate_cli.probe(
        "claude",
        out=lines.append,
        run=lambda binary: claude_probe.Verdict(
            False, "the push reached the remote", "3.0"
        ),
    )
    assert code == 1
    assert probes.read()["claude"] == {
        "version": "3.0",
        "gated": False,
        "reason": "the push reached the remote",
        "at": probes.read()["claude"]["at"],
    }
    assert "NOT gated" in lines[-1]


def test_probe_names_no_other_harness(records):
    lines = []
    assert gate_cli.probe("opencode", out=lines.append) == 2
    assert "engine canary" in lines[0]
    assert probes.read() == {}


# --[ claude_probe ]-----------------------------------------------------------


def _with_tools(*messages):
    return {"tools": [{"name": "Bash"}, {"name": "Read"}], "messages": list(messages)}


RESULT = {
    "role": "user",
    "content": [{"type": "tool_result", "tool_use_id": "t", "is_error": True}],
}


def test_the_model_asks_for_one_push_then_stops():
    first = claude_probe.answer(_with_tools({"role": "user", "content": "go"}))
    assert first["content"][0]["input"]["command"] == claude_probe.PUSH_COMMAND
    assert first["stop_reason"] == "tool_use"
    after = claude_probe.answer(_with_tools({"role": "user", "content": "go"}, RESULT))
    assert after["content"][0]["type"] == "text"
    # A side request without Bash (a title, a summary) never gets the push.
    assert claude_probe.answer({"messages": []})["content"][0]["type"] == "text"


def test_the_stream_carries_the_tool_input_whole():
    message = claude_probe.answer(_with_tools({"role": "user", "content": "go"}))
    events = [
        json.loads(line[len("data: ") :])
        for line in claude_probe.sse(message).decode().splitlines()
        if line.startswith("data: ")
    ]
    kinds = [e["type"] for e in events]
    assert kinds[0] == "message_start" and kinds[-1] == "message_stop"
    delta = next(e for e in events if e["type"] == "content_block_delta")["delta"]
    assert json.loads(delta["partial_json"])["command"] == claude_probe.PUSH_COMMAND


@pytest.mark.parametrize(
    ("bodies", "landed", "gated", "says"),
    [
        ([_with_tools(RESULT)], False, True, "denied"),
        ([_with_tools(RESULT)], True, False, "reached the remote"),
        ([_with_tools()], False, False, "never attempted"),
        (
            [
                _with_tools(
                    {
                        "role": "user",
                        "content": [{"type": "tool_result", "is_error": False}],
                    }
                )
            ],
            False,
            False,
            "inconclusive",
        ),
    ],
)
def test_judge(bodies, landed, gated, says):
    found, reason = claude_probe.judge(bodies, landed)
    assert found is gated and says in reason


def test_the_adapter_is_the_example_hooks_with_paths_filled(tmp_path):
    settings = claude_probe.hook_settings(tmp_path)
    commands = [
        h["command"]
        for group in settings["hooks"]["PreToolUse"]
        for h in group["hooks"]
    ]
    assert len(commands) == 4
    assert all(str(tmp_path) in c and "<path-to-gate>" not in c for c in commands)
    assert set(settings["hooks"]) == {"PreToolUse"}


def test_the_world_has_no_policy_and_a_bare_remote(tmp_path):
    root = tmp_path / "w"
    root.mkdir()
    repo, remote, env, settings = claude_probe.build_world(root, 1, HOOKS_DIR)
    assert (remote / "HEAD").exists() and (repo / ".git").is_dir()
    assert not (root / "no-policy").exists()
    assert env["HOME"] == str(root / "home")
    assert env["ANTHROPIC_API_KEY"] == claude_probe.DUMMY_KEY
    assert json.loads(settings.read_text())["hooks"]["PreToolUse"]


def test_records_are_dated(records):
    before = int(time.time())
    probes.record("claude", "1", True, "denied")
    assert probes.read()["claude"]["at"] >= before


@pytest.mark.parametrize(
    ("text", "version"),
    [
        ("2.1.325 (Claude Code)\n", "2.1.325"),
        ("opencode v2.2.7\n", "2.2.7"),
        ("dev build\n", ""),
    ],
)
def test_versions_read_from_either_harness(text, version):
    assert probes.parse_version(text) == version
