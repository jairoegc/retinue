# The front-end seam (change t3code-front-end): a fake T3 Code CLI, so no
# front-end or model is ever reached.

import json
import os
import subprocess
from pathlib import Path

import front_end
import pytest
import session_records
import test_session_shell as base

world = base.world
PIN = "0.1.13"
SESSION = "ses_abc123"


class FakeCLI:
    """Scripted answers per subcommand; records every argv and stdin."""

    def __init__(self, version=PIN, start=None, fail=(), no_project=False):
        self.calls = []
        self.no_project = no_project
        self.version = version
        self.start_out = (
            start
            if start is not None
            else json.dumps({"threadId": "thr_1", "sessionId": SESSION})
        )
        self.fail = set(fail)

    def __call__(self, argv, input="", **kwargs):
        self.calls.append((argv[1:], input))
        verb = " ".join(argv[1:3])
        if verb in self.fail or argv[1] in self.fail:
            return subprocess.CompletedProcess(argv, 1, "", "boom")
        if argv[1] == "--version":
            return subprocess.CompletedProcess(argv, 0, f"t3 {self.version}\n", "")
        if verb == "thread start":
            if self.no_project:
                return subprocess.CompletedProcess(
                    argv, 1, "", "No T3 Code project matches '/r'. Pass a project id."
                )
            return subprocess.CompletedProcess(argv, 0, self.start_out, "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def verbs(self):
        return [" ".join(a[:2]) for a, _ in self.calls]


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    d = tmp_path / "state"
    monkeypatch.setattr(front_end, "STATE_DIR", d)
    monkeypatch.setattr(front_end, "THREADS_FILE", d / "threads.json")
    return d


@pytest.fixture
def loaded(world):
    return session_records.instance.current()


def t3(cli: FakeCLI, pin=PIN, binary="/usr/local/bin/t3") -> front_end.T3Code:
    return front_end.T3Code(binary, pin, run=cli)


def open_with(loaded, cli, cwd=Path("/r/acme/planner"), instructions=None):
    return front_end.open_managed(
        loaded, cwd, "planner@acme: Q2", "claude-agent/sonnet", "do the thing",
        instructions, t3=t3(cli), wait_seconds=0,
    )  # fmt: skip


def test_a_thread_gets_the_prompt_on_stdin(loaded):
    cli = FakeCLI()
    opened = open_with(loaded, cli)
    assert (opened.session_id, opened.thread_id) == (SESSION, "thr_1")
    ((argv, stdin),) = [c for c in cli.calls if c[0][:2] == ["thread", "start"]]
    assert argv == ["thread", "start", "/r/acme/planner", "-", "--title", "planner@acme: Q2",
                    "--provider", "opencode", "--model", "claude-agent/sonnet", "--json"]  # fmt: skip
    assert stdin.endswith("do the thing")
    assert "do the thing" not in " ".join(argv)
    assert front_end.thread_of(SESSION) == "thr_1"


def test_instructions_lead_the_message_after_the_mark(loaded):
    cli = FakeCLI()
    open_with(loaded, cli, instructions="RULES")
    (stdin,) = [i for a, i in cli.calls if a[:2] == ["thread", "start"]]
    mark, rest = stdin.split("\n", 1)
    assert session_records.MARK_RE.fullmatch(mark)
    assert rest.startswith(front_end.RULES_HEADING) and "RULES" in rest
    assert rest.endswith("do the thing")


@pytest.mark.parametrize(
    "make, reason",
    [
        ({"binary": None}, "not installed"),
        ({"pin": None}, "no pinned"),
        ({"cli": {"version": "0.2.0"}}, "pinned 0.1.13"),
        ({"cli": {"fail": {"--version"}}}, "does not answer"),
        ({"cli": {"fail": {"thread start"}}}, "exited 1"),
        ({"cli": {"start": "not json"}}, "thread start failed"),
        ({"cli": {"start": "{}"}}, "named no thread"),
        ({"cli": {"no_project": True}}, "No T3 Code project"),
    ],
)
def test_every_front_end_problem_is_reported(loaded, make, reason):
    front = t3(
        FakeCLI(**make.get("cli", {})),
        pin=make.get("pin", PIN),
        binary=make.get("binary", "/usr/local/bin/t3"),
    )
    with pytest.raises(RuntimeError, match=reason):
        front_end.open_managed(loaded, Path("/r"), "n", "m", "hi", t3=front)


def test_the_session_is_found_by_its_mark_when_the_json_has_no_id(loaded):
    cli = FakeCLI(start=json.dumps({"thread": {"id": "thr_9"}}))

    def run(argv, input="", **kwargs):
        if argv[1:3] == ["thread", "start"]:
            mark = session_records.MARK_RE.search(input)[1]
            data = {"session": "ses_new1", "folder": "/r/a", "mark": mark}
            session_records.write(loaded, {**data, "pid": os.getpid()})
        return cli(argv, input=input, **kwargs)

    front = front_end.T3Code("/usr/local/bin/t3", PIN, run=run)
    opened = front_end.open_managed(loaded, Path("/r/a"), "n", "m", "hi", t3=front)
    assert (opened.session_id, opened.thread_id) == ("ses_new1", "thr_9")


def test_the_folder_is_added_as_its_own_project_before_the_start(loaded):
    # Else a repo inside another project's folder runs in that project's root.
    cli = FakeCLI()
    open_with(loaded, cli)
    assert cli.verbs()[-2:] == ["project add", "thread start"]
    (add,) = [a for a, _ in cli.calls if a[:2] == ["project", "add"]]
    assert add == ["project", "add", "/r/acme/planner", "--title", "planner"]


def test_a_folder_already_a_project_still_starts(loaded):
    cli = FakeCLI(fail={"project add"})
    assert open_with(loaded, cli).thread_id == "thr_1"
    assert cli.verbs()[-1] == "thread start"


def test_close_thread_forgets_and_leaves_the_thread(loaded):
    cli = FakeCLI()
    open_with(loaded, cli)
    calls = len(cli.calls)
    note = front_end.close_thread(SESSION)
    assert "thr_1 stays in T3 Code" in note
    assert len(cli.calls) == calls
    assert front_end.thread_of(SESSION) is None
    assert front_end.close_thread(SESSION) is None


def test_send_gives_the_thread_its_turn_on_stdin():
    cli = FakeCLI()
    t3(cli).send("mcp:1", "hello")
    ((argv, stdin),) = cli.calls
    assert argv == ["thread", "send", "mcp:1", "-", "--json"]
    assert stdin == "hello"


def test_configured_names():
    assert front_end.configured({}) is None
    assert front_end.configured({"front_end": "none"}) is None
    assert front_end.configured({"front_end": "other"}) is None
    assert front_end.configured({"front_end": "t3code"}) == "t3code"


def test_find_session_id_searches_nested_values():
    assert front_end.find_session_id({"a": [{"b": "ses_x1"}]}) == "ses_x1"
    assert front_end.find_session_id({"a": "ses_"}) is None
