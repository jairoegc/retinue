# The front-end seam (change t3code-front-end): a fake T3 Code CLI and a fake
# server client, so no front-end, server or model is ever reached.

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import front_end

PIN = "0.1.13"
SESSION = "ses_abc123"


class FakeCLI:
    """Scripted answers per subcommand; records every argv and stdin."""

    def __init__(self, version=PIN, start=None, fail=(), no_project=0):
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
                self.no_project -= 1
                return subprocess.CompletedProcess(
                    argv, 1, "", "No T3 Code project matches '/r'. Pass a project id."
                )
            return subprocess.CompletedProcess(argv, 0, self.start_out, "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def verbs(self):
        return [" ".join(a[:2]) for a, _ in self.calls]


class FakeClient:
    def __init__(self, sessions=None):
        self.opened, self.sessions = [], sessions or []

    def open_session(self, name, cwd, model, text, instructions=None):
        self.opened.append((name, str(cwd), model, text, instructions))
        return "ses_direct1"

    def list_sessions(self):
        return self.sessions


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    d = tmp_path / "state"
    monkeypatch.setattr(front_end, "STATE_DIR", d)
    monkeypatch.setattr(front_end, "THREADS_FILE", d / "threads.json")
    monkeypatch.setattr(front_end, "FALLBACKS_FILE", d / "fallbacks.jsonl")
    monkeypatch.setattr(front_end, "LAST_FAILURE_FILE", d / "last-failure")
    monkeypatch.setattr(front_end, "LOOKUP_WINDOW_SECONDS", 0)
    return d


def t3(cli: FakeCLI, pin=PIN, binary="/usr/local/bin/t3") -> front_end.T3Code:
    return front_end.T3Code(binary, pin, run=cli)


def open_with(front, client, t3client, instructions=None, now=lambda: 1000.0):
    return front_end.open_session(
        front, client, Path("/r/acme/planner"), "planner@acme: Q2", "claude-agent/sonnet",
        "do the thing", instructions, t3=t3client, now=now,
    )  # fmt: skip


def test_no_front_end_opens_direct_and_logs_nothing(state):
    client = FakeClient()
    opened = open_with(None, client, None)
    assert (opened.session_id, opened.via, opened.thread_id) == (
        "ses_direct1",
        "server",
        None,
    )
    assert not (state / "fallbacks.jsonl").exists()


def test_t3code_opens_a_thread_with_the_prompt_on_stdin(state):
    cli, client = FakeCLI(), FakeClient()
    opened = open_with("t3code", client, t3(cli))
    assert (opened.session_id, opened.via, opened.thread_id) == (
        SESSION,
        "t3code",
        "thr_1",
    )
    assert client.opened == []
    ((argv, stdin),) = [c for c in cli.calls if c[0][:2] == ["thread", "start"]]
    assert argv == ["thread", "start", "/r/acme/planner", "-", "--title", "planner@acme: Q2",
                    "--provider", "opencode", "--model", "claude-agent/sonnet", "--json"]  # fmt: skip
    assert stdin == "do the thing"
    assert "do the thing" not in " ".join(argv)
    assert front_end.thread_of(SESSION) == "thr_1"


def test_instructions_lead_the_first_message():
    cli = FakeCLI()
    open_with("t3code", FakeClient(), t3(cli), instructions="RULES")
    (stdin,) = [i for a, i in cli.calls if a[:2] == ["thread", "start"]]
    assert stdin.startswith(front_end.RULES_HEADING) and "RULES" in stdin
    assert stdin.endswith("do the thing")


@pytest.mark.parametrize(
    "make, reason",
    [
        (lambda: t3(FakeCLI(), binary=None), "not installed"),
        (lambda: t3(FakeCLI(), pin=None), "no pinned"),
        (lambda: t3(FakeCLI(version="0.2.0")), "pinned 0.1.13"),
        (lambda: t3(FakeCLI(fail={"--version"})), "does not answer"),
        (lambda: t3(FakeCLI(fail={"thread start"})), "thread start failed"),
        (lambda: t3(FakeCLI(start="not json")), "thread start failed"),
        (lambda: t3(FakeCLI(start="{}")), "named no thread"),
    ],
)
def test_every_front_end_problem_falls_back_and_is_logged(state, make, reason):
    client = FakeClient()
    opened = open_with("t3code", client, make())
    assert opened.via == "server" and opened.session_id == "ses_direct1"
    assert reason in opened.reason
    assert len(client.opened) == 1
    (entry,) = front_end.fallbacks_since(0)
    assert reason in entry["reason"]


def test_a_failure_cools_down_for_a_minute(state):
    broken = t3(FakeCLI(fail={"thread start"}))
    open_with("t3code", FakeClient(), broken, now=lambda: 1000.0)
    cli = FakeCLI()
    opened = open_with("t3code", FakeClient(), t3(cli), now=lambda: 1030.0)
    assert opened.via == "server" and "less than a minute" in opened.reason
    assert cli.calls == []
    later = open_with("t3code", FakeClient(), t3(FakeCLI()), now=lambda: 1061.0)
    assert later.via == "t3code"


def test_session_found_by_title_when_the_json_has_no_id():
    cli = FakeCLI(start=json.dumps({"thread": {"id": "thr_9"}}))
    sessions = [
        {"id": "ses_old1", "title": "planner@acme: Q2",
         "location": {"directory": "/r/acme/planner"}, "time": {"created": 1_000.0}},
        {"id": "ses_new1", "title": "planner@acme: Q2",
         "location": {"directory": "/r/acme/planner"}, "time": {"created": 1_000_500.0}},
    ]  # fmt: skip
    opened = open_with("t3code", FakeClient(sessions), t3(cli))
    assert (opened.session_id, opened.thread_id) == ("ses_new1", "thr_9")


def test_no_session_found_raises_and_never_runs_the_task_twice():
    cli = FakeCLI(start=json.dumps({"threadId": "thr_9"}))
    client = FakeClient([])
    with pytest.raises(RuntimeError, match="thr_9"):
        open_with("t3code", client, t3(cli))
    assert client.opened == []
    (entry,) = front_end.fallbacks_since(0)
    assert "could not be found" in entry["reason"]


def test_a_folder_in_no_project_is_added_then_started_once_more():
    cli = FakeCLI(no_project=1)
    opened = open_with("t3code", FakeClient(), t3(cli))
    assert opened.via == "t3code"
    assert cli.verbs()[-3:] == ["thread start", "project add", "thread start"]
    (add,) = [a for a, _ in cli.calls if a[:2] == ["project", "add"]]
    assert add == ["project", "add", "/r/acme/planner", "--title", "planner"]


def worktree(tmp_path, gitfile="gitdir: /r/repo/.git/worktrees/wt-feat\n"):
    wt = tmp_path / ".wt-repo-feat"
    wt.mkdir()
    (wt / ".git").write_text(gitfile)
    return wt


def start_in(cwd, cli):
    return front_end.open_session(
        "t3code", FakeClient(), cwd, "dev@acme: feat", "claude-agent/sonnet",
        "do the thing", None, t3=t3(cli), now=lambda: 1000.0,
    )  # fmt: skip


def test_a_linked_worktree_is_added_as_its_own_project_before_the_start(tmp_path):
    # 0.1.13 maps a worktree path to its main checkout's project, so the
    # thread would run outside the dev task's worktree (found live).
    wt = worktree(tmp_path)
    cli = FakeCLI()
    opened = start_in(wt, cli)
    assert opened.via == "t3code"
    assert cli.verbs() == ["--version", "project add", "thread start"]
    (add,) = [a for a, _ in cli.calls if a[:2] == ["project", "add"]]
    assert add == ["project", "add", str(wt), "--title", wt.name]


def test_a_worktree_already_a_project_still_starts(tmp_path):
    cli = FakeCLI(fail={"project add"})
    opened = start_in(worktree(tmp_path), cli)
    assert opened.via == "t3code"
    assert cli.verbs()[-1] == "thread start"


@pytest.mark.parametrize(
    "gitfile",
    [None, "gitdir: /r/repo/.git/modules/sub\n"],
    ids=["main checkout", "submodule"],
)
def test_a_main_checkout_or_submodule_is_not_added(tmp_path, gitfile):
    if gitfile is None:
        cwd = tmp_path / "repo"
        (cwd / ".git").mkdir(parents=True)
    else:
        cwd = worktree(tmp_path, gitfile)
    cli = FakeCLI()
    start_in(cwd, cli)
    assert "project add" not in cli.verbs()


def test_a_folder_that_stays_outside_every_project_falls_back():
    cli = FakeCLI(no_project=2)
    opened = open_with("t3code", FakeClient(), t3(cli))
    assert opened.via == "server" and "No T3 Code project" in opened.reason


def test_direct_errors_propagate_when_no_front_end():
    class Broken(FakeClient):
        def open_session(self, *a, **k):
            raise RuntimeError("session create failed (status 500)")

    with pytest.raises(RuntimeError):
        open_with(None, Broken(), None)


def test_close_thread_forgets_and_leaves_the_thread():
    cli = FakeCLI()
    open_with("t3code", FakeClient(), t3(cli))
    calls = len(cli.calls)
    note = front_end.close_thread(SESSION)
    assert "thr_1 stays in T3 Code" in note
    assert len(cli.calls) == calls
    assert front_end.thread_of(SESSION) is None
    assert front_end.close_thread(SESSION) is None


def test_start_thread_opens_and_maps_or_says_why_not(state):
    got = front_end.start_thread(
        FakeClient(), Path("/r"), "n", "m", "hi", t3(FakeCLI()), now=lambda: 1000.0
    )
    assert (got.session_id, got.thread_id) == (SESSION, "thr_1")
    assert front_end.thread_of(SESSION) == "thr_1"
    why = front_end.start_thread(
        FakeClient(), Path("/r"), "n", "m", "hi", t3(FakeCLI(fail={"thread start"})),
        now=lambda: 2000.0,
    )  # fmt: skip
    assert isinstance(why, str) and "thread start failed" in why
    assert front_end.recent_failure(2030.0)
    assert front_end.start_thread(FakeClient(), Path("/r"), "n", "m", "hi", None, now=lambda: 3000.0) == (
        "no front-end client"
    )  # fmt: skip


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
