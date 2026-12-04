import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import spawn


@pytest.fixture
def repo(tmp_path, monkeypatch):
    # A fake ~/repo with one org repo and the orchestrator's home inside it.
    root = tmp_path / "repo"
    (root / "acme/vision-app").mkdir(parents=True)
    (root / "acme/planning").mkdir(parents=True)
    (root / "agents/chief").mkdir(parents=True)
    monkeypatch.setattr(spawn, "REPO_ROOT", root)
    monkeypatch.setattr(spawn, "INSTANCE_HOME", root / "agents/chief")
    return root


def roster(root: Path) -> dict:
    return {
        "agents": {
            "chief@personal": {
                "role": "orchestrator",
                "home": str(root / "agents/chief"),
            },
            "planner@acme": {
                "role": "planner",
                "home": str(root / "acme/planning"),
            },
        }
    }


def test_agent_target_resolves_to_its_repo_and_keeps_its_name(repo):
    cwd, label = spawn.resolve_target("planner@acme", roster(repo))
    assert cwd == (repo / "acme/planning").resolve()
    assert label == "planner@acme"


def test_plain_repo_target_is_labelled_repo_at_org(repo):
    target = str(repo / "acme/vision-app")
    assert spawn.resolve_target(target, roster(repo))[1] == "vision-app@acme"


def make_worktree(root: Path, main: Path, name: str) -> Path:
    # What `git worktree add` leaves behind: a .git *file* pointing home.
    tree = root / "acme" / name
    tree.mkdir()
    (main / ".git/worktrees" / name).mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {main}/.git/worktrees/{name}\n")
    return tree


def test_worktree_of_an_agent_repo_is_labelled_with_the_agent(repo):
    tree = make_worktree(repo, repo / "acme/planning", ".wt-planning-feat-x")
    assert spawn.resolve_target(str(tree), roster(repo))[1] == "planner@acme"


def test_worktree_of_a_plain_repo_is_labelled_with_the_main_repo(repo):
    tree = make_worktree(repo, repo / "acme/vision-app", ".wt-vision-app-fix-y")
    assert spawn.resolve_target(str(tree), roster(repo))[1] == "vision-app@acme"


def test_agent_home_given_as_a_path_keeps_the_agent_name(repo):
    target = str(repo / "acme/planning")
    assert spawn.resolve_target(target, roster(repo))[1] == "planner@acme"


def test_org_relative_target_resolves_from_the_repo_root(repo, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cwd, label = spawn.resolve_target("acme/vision-app", roster(repo))
    assert (cwd, label) == ((repo / "acme/vision-app").resolve(), "vision-app@acme")


def test_short_id_completes_with_the_callers_org(repo):
    _, label = spawn.resolve_target("vision-app", roster(repo), caller_org="acme")
    assert label == "vision-app@acme"


def test_implicit_full_id(repo):
    assert spawn.resolve_target("vision-app@acme", roster(repo))[1] == "vision-app@acme"


def test_ambiguous_short_id_lists_the_candidates(repo):
    (repo / "personal/vision-app").mkdir(parents=True)
    with pytest.raises(
        spawn.DelegationError, match="vision-app@acme, vision-app@personal"
    ):
        spawn.resolve_target("vision-app", roster(repo))


def test_target_outside_repo_root_is_refused(repo, tmp_path):
    with pytest.raises(spawn.DelegationError, match="not a folder under an org folder"):
        spawn.resolve_target(str(tmp_path), roster(repo))


def test_orchestrator_does_not_spawn_itself(repo):
    with pytest.raises(spawn.DelegationError, match="itself"):
        spawn.resolve_target("chief@personal", roster(repo))


def test_handoff_without_a_delegated_session_is_refused(repo, monkeypatch):
    (repo / "roster.json").write_text(json.dumps(roster(repo)))
    monkeypatch.setattr(spawn, "ROSTER_PATH", repo / "roster.json")
    monkeypatch.setattr(spawn, "load_sessions", dict)
    with pytest.raises(spawn.DelegationError, match="No delegated session"):
        spawn.handoff("planner@acme", "J2", None)


def test_session_name_leads_with_the_persona_of_a_roster_agent(monkeypatch):
    monkeypatch.setattr(
        spawn.cast,
        "session_label",
        lambda _inst, agent_id: f"Atlas@{agent_id.split('@')[1]}",
    )
    assert spawn.session_name("planner@acme", "Q2") == "Atlas@acme: Q2"


# --[ provider policy: an agent whose own record breaks it is refused ]-------
#
# Roster agents are checked; a plain repo's synthesized id is not an agent.


@pytest.fixture
def policy_spawn(repo, tmp_path, monkeypatch):
    # bad@acme names a provider its org does not list; returns run calls.
    data = roster(repo)
    data["agents"]["bad@acme"] = {
        "role": "planner",
        "home": str(repo / "acme/vision-app"),
        "org": "acme",
        "provider": "deepseek",
        "harness": "claude",
    }
    data["org_providers"] = {"acme": ["subscription", "copilot", "free"]}
    (repo / "roster.json").write_text(json.dumps(data))
    monkeypatch.setattr(spawn, "ROSTER_PATH", repo / "roster.json")
    monkeypatch.setattr(spawn, "SESSIONS_PATH", tmp_path / "sessions.json")
    monkeypatch.setattr(spawn, "check_provider_env", lambda: None)
    calls = []

    def fake_open(agent, label, cwd, title, task, server, model=None):
        calls.append({"agent": agent, "label": label, "model": model})
        return "ses_n1"

    monkeypatch.setattr(spawn, "open_opencode_session", fake_open)
    return calls


def test_open_refuses_an_agent_that_breaks_the_provider_policy(policy_spawn):
    with pytest.raises(spawn.DelegationError, match="not in org acme's provider list"):
        spawn.open_session("bad@acme", "t", None)
    assert policy_spawn == []


def test_handoff_refuses_an_agent_that_breaks_the_provider_policy(
    policy_spawn, monkeypatch
):
    monkeypatch.setattr(spawn, "load_sessions", lambda: {"bad@acme": "sid"})
    with pytest.raises(spawn.DelegationError, match="not in org acme's provider list"):
        spawn.handoff("bad@acme", "t", None)
    assert policy_spawn == []


def test_open_of_a_repo_without_an_agent_is_not_refused(policy_spawn, repo):
    folder = repo / "acme/new-repo"
    folder.mkdir()
    assert spawn.open_session(str(folder), "t", "go") == "ses_n1"
    (opened,) = policy_spawn
    # No roster record: the subscription's default, never a paid provider.
    assert opened["agent"] == {} and opened["label"] == "new-repo@acme"
    assert opened["model"] == spawn.DEFAULT_MODELS[spawn.SUBSCRIPTION]


def test_close_deletes_an_opencode_session_we_opened(monkeypatch, tmp_path):
    monkeypatch.setattr(spawn, "SPAWNED_PATH", tmp_path / "spawned.json")
    spawn.record("ses_abc123", "Plan@acme: x", str(tmp_path))
    removed = []

    class Client:
        def remove_session(self, session_id):
            removed.append(session_id)

    import oc_service

    monkeypatch.setattr(oc_service, "server_client", lambda: Client())
    spawn.close(["ses_abc123"])
    assert removed == ["ses_abc123"]
    assert "ses_abc123" not in spawn.load_spawned()


def test_close_refuses_an_opencode_session_it_did_not_open(monkeypatch, tmp_path):
    monkeypatch.setattr(spawn, "SPAWNED_PATH", tmp_path / "spawned.json")

    class Client:
        def remove_session(self, session_id):  # pragma: no cover - must not run
            raise AssertionError("must not reach the server")

    import oc_service

    monkeypatch.setattr(oc_service, "server_client", lambda: Client())
    with pytest.raises(
        spawn.DelegationError, match="not a session this orchestrator opened"
    ):
        spawn.close(["ses_other"])


def test_close_forgets_a_pre_cutover_claude_line_without_a_server(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(spawn, "SPAWNED_PATH", tmp_path / "spawned.json")
    spawned = {"78e5aa9e": {"name": "x", "cwd": str(tmp_path), "opened_at": 0}}
    (tmp_path / "spawned.json").write_text(json.dumps(spawned))
    import oc_service

    monkeypatch.setattr(
        oc_service, "server_client", lambda: pytest.fail("no server call")
    )
    spawn.close(["78e5aa9e"])
    assert spawn.load_spawned() == {}


def test_close_treats_an_already_deleted_session_as_gone(monkeypatch, tmp_path):
    monkeypatch.setattr(spawn, "SPAWNED_PATH", tmp_path / "spawned.json")
    spawn.record("ses_abc123", "Plan@acme: x", str(tmp_path))

    class Client:
        def remove_session(self, session_id):
            raise RuntimeError("session remove failed (status 404)")

    import oc_service

    monkeypatch.setattr(oc_service, "server_client", lambda: Client())
    spawn.close(["ses_abc123"])
    assert "ses_abc123" not in spawn.load_spawned()


def test_live_sessions_are_the_opencode_servers(monkeypatch):
    session = SimpleNamespace(session_id="ses_x", state="asleep")
    live = spawn.live_sessions(lambda now: ([session], ""))
    assert live == {"ses_x": {"id": "ses_x", "status": "asleep"}}


def test_an_unreadable_server_list_leaves_no_session_live():
    assert spawn.live_sessions(lambda now: ([], "server down")) == {}


# --[ hand-off of an OpenCode agent (design D7) ]------------------------------


def opencode_roster(root: Path) -> dict:
    data = roster(root)
    data["agents"]["oc@acme"] = {
        "role": "planner",
        "home": str(root / "acme/planning"),
        "harness": "opencode",
        "provider": "subscription",
        "model": "claude-agent/sonnet",
    }
    return data


@pytest.fixture
def opencode_handoff(repo, monkeypatch):
    (repo / "roster.json").write_text(json.dumps(opencode_roster(repo)))
    monkeypatch.setattr(spawn, "ROSTER_PATH", repo / "roster.json")
    monkeypatch.setattr(spawn, "SESSIONS_PATH", repo / "sessions.json")
    monkeypatch.setattr(spawn, "check_provider_env", lambda: None)
    monkeypatch.setattr(
        spawn,
        "load_sessions",
        lambda: {"oc@acme": {"session": "ses_abc", "provider": "deepseek"}},
    )
    monkeypatch.setattr(
        spawn,
        "checked_opencode_choice",
        lambda roster, label, agent, tier=None: ("deepseek", "deepseek/deepseek-chat"),
    )
    monkeypatch.setattr(spawn, "SPAWNED_PATH", repo / "spawned.json")
    seen = {}

    def fake_open(agent, label, cwd, title, task, server, model=None):
        seen.update(
            agent=agent,
            label=label,
            cwd=cwd,
            title=title,
            task=task,
            server=server,
            model=model,
        )
        return "ses_new"

    monkeypatch.setattr(spawn, "open_opencode_session", fake_open)
    seen["repo"] = repo
    return seen


def test_opencode_handoff_opens_the_server_with_the_answer_and_session(
    opencode_handoff,
):
    assert (
        spawn.handoff("oc@acme", "J2", "the answer", server="http://127.0.0.1:4096")
        == "ses_new"
    )
    seen = opencode_handoff
    assert seen["label"] == "oc@acme"
    assert seen["server"] == "http://127.0.0.1:4096"
    assert seen["model"] == "deepseek/deepseek-chat"
    assert "ses_abc" in seen["task"] and "deepseek" in seen["task"]
    assert seen["task"].startswith(spawn.HANDOFF_NOTE)
    assert seen["task"].rstrip().endswith("Continue from there.")
    assert "the answer" in seen["task"]
    line = json.loads((seen["repo"] / "spawned.json").read_text())["ses_new"]
    assert (line["agent"], line["provider"]) == ("oc@acme", "deepseek")


def test_opencode_handoff_drops_the_stored_session(opencode_handoff):
    spawn.handoff("oc@acme", "J2", "the answer", server="http://127.0.0.1:4096")
    stored = json.loads((opencode_handoff["repo"] / "sessions.json").read_text())
    assert "oc@acme" not in stored


def test_opencode_handoff_without_a_server_flag_still_opens(opencode_handoff):
    assert spawn.handoff("oc@acme", "J2", "the answer") == "ses_new"


def test_opencode_handoff_needs_the_answer_restated(opencode_handoff):
    with pytest.raises(spawn.DelegationError, match="restated"):
        spawn.handoff("oc@acme", "J2", None, server="http://127.0.0.1:4096")
