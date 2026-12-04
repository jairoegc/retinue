# local_mcp (agent-memory 2.1): MCP servers whose writes stay on this machine.
# The operator names them in instance.json; their tools are not drafted,
# except tools whose words match the server's `gated` list.

import json

import pytest
from gate_helpers import decision

HOOK = "guard_external_writes.py"
PLANNER = "repo/acme/planning"
SERVER = {"by": "operator", "on": "2026-12-03", "gated": ["delete", "merge"]}


@pytest.fixture
def declared(instance_dir):
    path = instance_dir / "instance.json"
    data = json.loads(path.read_text())
    data["local_mcp"] = {"memstore": SERVER}
    path.write_text(json.dumps(data))


def call(home, tool, **extra):
    event = {"tool_name": tool, "tool_input": {"content": "note"}, **extra}
    return {**event, "cwd": str(home / PLANNER)}


def execute(home, code):
    return call(home, "mcp__opencode__execute", tool_input={"code": code})


def test_a_save_is_not_drafted(run_hook, home, declared):
    assert decision(run_hook(HOOK, call(home, "mcp__memstore__mem_save"))) != "deny"


def test_a_delegated_run_may_save_too(run_hook, home, declared):
    event = call(home, "mcp__memstore__mem_save")
    assert decision(run_hook(HOOK, event, delegated=True)) != "deny"


@pytest.mark.parametrize("tool", ["mem_delete", "mem_merge_projects", "delete_all"])
def test_gated_words_stay_drafts(run_hook, home, declared, tool):
    event = call(home, f"mcp__memstore__{tool}")
    assert decision(run_hook(HOOK, event)) == "deny"


def test_another_server_is_still_drafted(run_hook, home, declared):
    assert decision(run_hook(HOOK, call(home, "mcp__other__mem_save"))) == "deny"


def test_without_the_declaration_nothing_changes(run_hook, home):
    assert decision(run_hook(HOOK, call(home, "mcp__memstore__mem_save"))) == "deny"


def test_a_payload_calling_only_the_local_server_passes(run_hook, home, declared):
    code = 'await tools.memstore.mem_save({content: "x"}); return 1'
    assert decision(run_hook(HOOK, execute(home, code))) != "deny"


@pytest.mark.parametrize(
    "extra",
    [
        "await tools.memstore.mem_delete({id: 1});",
        "await tools.other.mem_save({});",
        'await fetch("https://example.org");',
    ],
)
def test_a_payload_with_anything_else_is_drafted(run_hook, home, declared, extra):
    code = 'await tools.memstore.mem_save({content: "x"});\n' + extra
    assert decision(run_hook(HOOK, execute(home, code))) == "deny"


def test_a_secret_in_a_memory_save_is_refused(run_hook, home, declared):
    secret = "sk-" + "a1B2c3D4" * 5
    event = call(home, "mcp__memstore__mem_save", tool_input={"content": secret})
    assert decision(run_hook("guard_secrets.py", event)) == "deny"
