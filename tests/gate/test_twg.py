# The Teamwork Graph CLI (`twg`) under the gate: its own command map decides
# read or write, the map is cached per binary and fails closed, and the
# instance may keep the CLI to some orgs. A stub `twg` prints a small map.

import json
import os
import re
import stat
import sys
from pathlib import Path

import pytest
from gate_helpers import decision, reason

HOOK = "guard_external_writes.py"
SECRETS = "guard_secrets.py"
APPROVE = "record_approval.py"

HELP_MAP = {
    "type": "command_map",
    "ver": 1,
    "sections": [
        {
            "name": "Setup and admin",
            "entries": [
                {
                    "path": "(top level)",
                    "commands": ["doctor", "help-map", "login*", "whoami"],
                }
            ],
        },
        {
            "name": "Products",
            "entries": [
                {"path": "context get", "access": "read"},
                {"path": "jira workitem", "commands": ["get", "create*", "list"]},
                {"path": "jira workitem comment", "commands": ["list", "add*"]},
                {"path": "confluence page", "commands": ["get", "update*"]},
                {"path": "rovo", "commands": ["search"]},
                {"path": "insights query", "commands": ["ai?", "sql?"]},
                {"path": "pull-requests", "commands": ["get (prs-get)"]},
            ],
        },
    ],
}


def bash(command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def write_stub(folder: Path, payload: str, exit_code: int = 0) -> Path:
    """A `twg` that answers `help-map` and counts its calls."""
    folder.mkdir(parents=True, exist_ok=True)
    stub = folder / "twg"
    calls = folder / "calls"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"open({str(calls)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"sys.stdout.write({payload!r})\n"
        f"sys.exit({exit_code})\n"
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return stub


def help_map_calls(stub: Path) -> int:
    calls = stub.parent / "calls"
    if not calls.exists():
        return 0
    return sum(
        1 for line in calls.read_text().splitlines() if line.startswith("help-map")
    )


@pytest.fixture
def stub(home: Path) -> Path:
    return write_stub(home / "bin", json.dumps(HELP_MAP))


@pytest.fixture
def run(run_hook, stub):
    path = f"{stub.parent}{os.pathsep}{os.defpath}"

    def call(command: str, **kwargs):
        return run_hook(HOOK, bash(command), path=path, **kwargs)

    return call


# --[ reads pass, writes gate ]------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "twg jira workitem get ACME-12",
        "TWG_AGENT_DEFAULTS=1 twg jira workitem get ACME-12 -o json",
        "twg -o json --site acme confluence page get 42",
        "twg --mode agent confluence page get 42",
        "twg --mode user -o json confluence page get 42",
        "twg --output-summary auto -o json jira workitem list --jql 'x'",
        "twg --output-summary -o json jira workitem list",
        "twg --select=data.items.key jira workitem get ACME-1",
        'twg rovo search "how do I delete a page"',
        "twg context get ari:x",
        "twg pull-requests prs-get 1",
        "twg jira workitem comment list ACME-1",
        "twg jira workitem create --help",
        "twg jira workitem --help",
        "twg jira",
        "twg jira workitem",
        "twg --version",
        "twg",
        "twg doctor -o json",
        "twg whoami",
    ],
)
def test_reads_help_and_diagnostics_pass(run, command):
    assert decision(run(command)) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "twg jira workitem create --project ACME --summary x",
        "twg jira workitem comment add ACME-1 --body hi",
        "twg jira workitem frobnicate ACME-1",
        "twg jira --bogus get workitem",
        # Greedy option-argument: this sets the summary, it isn't help.
        "twg jira workitem create --summary --help",
        "twg jira workitem create --project X --help",
        "git status && twg jira workitem create --summary x",
    ],
)
def test_writes_unknown_and_unmatched_need_approval(run, command):
    result = run(command)
    assert decision(result) == "deny"
    assert "draft id" in reason(result)


@pytest.mark.parametrize(
    "command",
    [
        "twg confluence page update 42 --body x",
        "twg -o json confluence page update 42",
        "twg --mode agent confluence page update 42",
        "twg insights query sql 'select 1'",
        "twg insights query ai x",
        "twg login --force",
    ],
)
def test_exempted_kinds_pass_without_a_card(run, command):
    """Confluence and Atlassian, by the operator's choice (EST-31)."""
    assert decision(run(command)) == "allow"


def test_full_path_is_judged_like_the_name(run_hook, stub):
    read = run_hook(HOOK, bash(f"{stub} jira workitem get ACME-1"))
    write = run_hook(HOOK, bash(f"{stub} jira workitem create --summary x"))
    assert decision(read) == "allow"
    assert decision(write) == "deny"


def test_write_after_approval_runs_once(run, run_hook):
    command = "twg jira workitem create --summary x"
    approval_id = re.search(r"draft id ([0-9a-f]{12})", reason(run(command))).group(1)
    run_hook(APPROVE, {"prompt": f"approve {approval_id}"})
    assert decision(run(command)) == "allow"
    assert decision(run(command)) == "deny"


def test_delegated_write_returns_a_draft(run):
    result = run("twg confluence page update 42 --body x", delegated=True)
    assert decision(result) == "deny"
    assert "delegated runs never write externally" in reason(result)


def test_delegated_read_passes(run):
    assert decision(run("twg confluence page get 42", delegated=True)) == "allow"


def test_pending_record_names_the_product(run, home):
    run("twg jira workitem create --summary x")
    records = list((home / ".local/state/retinue/pending").glob("*"))
    assert records
    assert "jira" in records[0].read_text()


# --[ the map: cached, rebuilt, fail closed ]----------------------------------


def test_map_is_cached_per_binary(run, stub):
    run("twg jira workitem get A-1")
    run("twg jira workitem get A-2")
    assert help_map_calls(stub) == 1


def test_new_binary_rebuilds_the_map(run, stub):
    run("twg jira workitem get A-1")
    stat_before = stub.stat()
    stub.write_text(stub.read_text() + "\n")
    os.utime(stub, ns=(stat_before.st_atime_ns, stat_before.st_mtime_ns + 10**9))
    run("twg jira workitem get A-2")
    assert help_map_calls(stub) == 2


@pytest.mark.parametrize(
    "payload, exit_code",
    [
        ("not json", 0),
        (json.dumps(HELP_MAP), 1),
        (json.dumps({"sections": [{"entries": [{"path": "x", "commands": [7]}]}]}), 0),
        (json.dumps({"type": "command_map"}), 0),
    ],
)
def test_no_usable_map_gates_reads(run_hook, home, payload, exit_code):
    folder = home / "badbin"
    write_stub(folder, payload, exit_code)
    path = f"{folder}{os.pathsep}{os.defpath}"
    read = run_hook(HOOK, bash("twg jira workitem get A-1"), path=path)
    assert decision(read) == "deny"
    assert "draft id" in reason(read)
    # Help and diagnostics need no map.
    assert decision(run_hook(HOOK, bash("twg doctor"), path=path)) == "allow"
    assert decision(run_hook(HOOK, bash("twg --help"), path=path)) == "allow"


def test_twg_not_installed_gates_reads(run_hook, home):
    empty = home / "nothing"
    empty.mkdir()
    result = run_hook(HOOK, bash("twg jira workitem get A-1"), path=str(empty))
    assert decision(result) == "deny"


@pytest.mark.parametrize(
    "event",
    [
        bash("echo '{}' > ~/.local/state/retinue/twg-map.json"),
        {
            "tool_name": "Write",
            "tool_input": {
                "file_path": "/h/.local/state/retinue/twg-map.json",
                "content": "{}",
            },
        },
    ],
)
def test_agents_cannot_touch_the_map(run_hook, event):
    result = run_hook(SECRETS, event)
    assert decision(result) == "deny"
    assert "twg command map" in reason(result)


# --[ scoped to orgs ]---------------------------------------------------------


@pytest.fixture
def scoped(instance_dir: Path, home: Path) -> Path:
    data = json.loads((instance_dir / "instance.json").read_text())
    data["repo_root"] = str(home / "repo")
    data["orgs"] = {"personal": {}, "acme": {}, "globex": {}}
    data["scoped_clis"] = {"twg": ["acme", "globex"]}
    (instance_dir / "instance.json").write_text(json.dumps(data))
    for folder in ("acme/planning", "globex/context", "agents/ledger"):
        (home / "repo" / folder).mkdir(parents=True, exist_ok=True)
    return home / "repo"


def test_org_session_reads(run, scoped):
    for folder in ("acme/planning", "globex/context", "acme", "globex/context/sub"):
        result = run("twg confluence page get 42", project_dir=str(scoped / folder))
        assert decision(result) == "allow", folder


def test_org_session_write_still_drafts(run, scoped):
    result = run(
        "twg jira workitem create --summary x",
        project_dir=str(scoped / "acme/planning"),
    )
    assert decision(result) == "deny"
    assert "draft id" in reason(result)


@pytest.mark.parametrize("folder", ["agents/ledger", "agents/chief", ""])
def test_other_sessions_are_refused(run, scoped, home, folder):
    project = str(scoped / folder) if folder else str(home / "elsewhere")
    result = run("twg jira workitem get ACME-12", project_dir=project)
    assert decision(result) == "deny"
    assert "twg runs only in acme, globex sessions" in reason(result)
    assert "draft id" not in reason(result)


@pytest.mark.parametrize(
    "command", ["twg doctor -o json", "twg --version", "twg whoami"]
)
def test_diagnostics_pass_anywhere(run, scoped, command):
    result = run(command, project_dir=str(scoped / "agents/ledger"))
    assert decision(result) == "allow"


def test_unscoped_programs_are_untouched(run, scoped):
    result = run("ls -la", project_dir=str(scoped / "agents/ledger"))
    assert decision(result) == "allow"


def test_without_the_key_twg_runs_everywhere(run, home):
    (home / "repo/agents/ledger").mkdir(parents=True)
    result = run(
        "twg jira workitem get A-1", project_dir=str(home / "repo/agents/ledger")
    )
    assert decision(result) == "allow"
