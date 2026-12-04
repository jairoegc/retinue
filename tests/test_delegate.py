import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import delegate
import instance
import runtime
from headless import RunResult

ROSTER = {
    "agents": {
        "chief@personal": {"delegable": False},
        "planner@acme": {
            "delegable": True,
            "allowed_tools": ["Read", "mcp__claude_ai_Atlassian_Rovo"],
            "max_turns": 20,
        },
    }
}


def test_unlisted_agent_is_refused_with_the_valid_list():
    with pytest.raises(delegate.DelegationError, match="Valid: planner@acme"):
        delegate.resolve_agent("swarm@personal", ROSTER)


def test_non_delegable_agent_is_refused():
    with pytest.raises(delegate.DelegationError):
        delegate.resolve_agent("chief@personal", ROSTER)


def test_provider_variable_is_refused_and_named(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://example.invalid")
    with pytest.raises(delegate.DelegationError, match="ANTHROPIC_BASE_URL"):
        delegate.check_provider_env()


CLAUDE = {"harness": "claude"}


def test_repo_without_gate_hooks_is_refused(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/settings.json").write_text("{}")
    with pytest.raises(delegate.DelegationError, match="guard_secrets.py"):
        delegate.check_gate_installed(tmp_path, CLAUDE)


def test_hooks_in_local_settings_are_accepted(tmp_path):
    (tmp_path / ".claude").mkdir()
    hooks = " ".join(runtime.GATE_HOOKS)
    (tmp_path / ".claude/settings.local.json").write_text(json.dumps({"x": hooks}))
    delegate.check_gate_installed(tmp_path, CLAUDE)


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    # A one-agent roster on disk and no real preconditions; the OpenCode run
    # is where the run stops, so nothing starts.
    roster = {
        "agents": {
            "x": {
                "role": "planner",
                "delegable": True,
                "home": str(tmp_path),
                "allowed_tools": ["Read"],
                "max_turns": 2,
            }
        }
    }
    (tmp_path / "roster.json").write_text(json.dumps(roster))
    monkeypatch.setattr(delegate, "ROSTER_PATH", tmp_path / "roster.json")
    monkeypatch.setattr(delegate, "check_gate_installed", lambda home, agent=None: None)
    monkeypatch.setattr(delegate, "check_provider_env", lambda: None)
    seen = {}

    def stop_at_run(*args, **kwargs):
        seen["resume"] = kwargs["resume"]
        seen["model"] = kwargs["model"]
        raise delegate.DelegationError("stopped before running")

    monkeypatch.setattr(delegate, "_run_opencode_agent", stop_at_run)
    return seen


def test_delegation_runs_fresh_by_default(isolated):
    with pytest.raises(delegate.DelegationError, match="stopped"):
        delegate.delegate("x", "follow-up")
    assert isolated["resume"] is False


def test_resume_is_passed_to_the_run(isolated):
    with pytest.raises(delegate.DelegationError, match="stopped"):
        delegate.delegate("x", "follow-up", resume=True)
    assert isolated["resume"] is True


def test_a_claude_harness_is_refused(isolated, tmp_path):
    roster = json.loads((tmp_path / "roster.json").read_text())
    roster["agents"]["x"]["harness"] = "claude"
    (tmp_path / "roster.json").write_text(json.dumps(roster))
    with pytest.raises(delegate.DelegationError, match="'claude'"):
        delegate.delegate("x", "hi")
    assert isolated == {}


def test_routine_scoped_grants_join_only_their_routine(monkeypatch):
    records = [
        {"agent": "a@x", "path": "/any"},
        {"agent": "a@x", "path": "/weekly", "routine": "weekly"},
        {"agent": "b@x", "path": "/other"},
    ]
    monkeypatch.setattr(delegate, "load_grants", lambda home: records)
    assert delegate.granted_dirs("a@x", None) == ("/any",)
    assert delegate.granted_dirs("a@x", "weekly") == ("/any", "/weekly")


def test_cli_model_flag_reaches_the_command(isolated):
    assert delegate.main(["x", "hard one", "--model", "opus"]) == 1
    assert isolated["model"] == "opus"


def test_cli_model_flag_without_a_value_is_a_usage_error(isolated):
    assert delegate.main(["x", "hard one", "--model"]) == 2


def test_cli_task_flag_reaches_delegate(isolated, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        delegate, "delegate", lambda agent, prompt, **kw: seen.update(kw) or "ok"
    )
    assert delegate.main(["x", "hard one", "--task", "t-3"]) == 0
    assert seen["task"] == "t-3"


def test_cli_task_flag_without_a_value_is_a_usage_error(isolated):
    assert delegate.main(["x", "hard one", "--task"]) == 2


def test_summoner_is_the_agent_whose_home_holds_the_caller(tmp_path, monkeypatch):
    home = tmp_path / "planning"
    (home / "sub").mkdir(parents=True)
    roster = {"agents": {"planner@x": {"home": str(home)}}}
    assert delegate.summoner_id(roster, home / "sub") == "planner@x"


def test_summoner_defaults_to_the_orchestrator(tmp_path, monkeypatch):
    monkeypatch.setattr(
        delegate, "INSTANCE", type("I", (), {"orchestrator": {"id": "chief@x"}})()
    )
    roster = {"agents": {"planner@x": {"home": str(tmp_path / "planning")}}}
    assert delegate.summoner_id(roster, tmp_path / "elsewhere") == "chief@x"


def test_the_annotator_and_delegate_agree_on_the_summoner_variable():
    import product

    assert product.env("SUMMONER") == delegate.SUMMONER_ENV


def test_delegation_note_carries_the_mailbox_and_knowledge_lines():
    note = delegate.DELEGATION_NOTE
    assert note.startswith(delegate.INSTANCE.prompt("delegation-note"))
    assert note.endswith(delegate.KNOWLEDGE_NOTE)
    mailbox = delegate.MAILBOX_SCRIPT
    assert mailbox.is_absolute() and mailbox.exists()
    expected = f"python3 {mailbox} post {delegate.INSTANCE.orchestrator['id']} blocker"
    assert expected in note
    knowledge = delegate.KNOWLEDGE_SCRIPT
    assert knowledge.is_absolute() and knowledge.exists()
    assert f"python3 {knowledge} search" in note
    assert f"python3 {knowledge} propose" in note


def test_delegation_note_says_how_the_shell_is_checked():
    note = delegate.DELEGATION_NOTE
    assert delegate.SHELL_NOTE in note
    assert (
        "No `cd`" in delegate.SHELL_NOTE
        and "Read, Grep and Glob" in delegate.SHELL_NOTE
    )


def test_runs_may_post_and_read_knowledge_and_nothing_more():
    agent = {"allowed_tools": ["Read"], "max_turns": 3}
    tools = list(delegate.run_tools(agent))
    assert tools == ["Read", delegate.MAILBOX_TOOL, *delegate.KNOWLEDGE_TOOLS]
    assert [t.split()[-1] for t in delegate.KNOWLEDGE_TOOLS] == [
        "search:*)",
        "read:*)",
        "propose:*)",
    ]


# --[ provider policy: an agent whose own record breaks it is refused ]-------
#
# Only the bad agent is refused, only at call time, and before anything runs.

APPROVAL = {"classes": ["public"], "by": "op", "recorded": "2026-11-10"}


@pytest.fixture
def policy_run(monkeypatch, tmp_path):
    # A roster with a bad agent, an agent on a listed non-subscription
    # provider, and a plain one; returns the list of OpenCode runs.
    def agent(**extra):
        return {"role": "planner", "delegable": True, "home": str(tmp_path),
                "org": "acme", "allowed_tools": ["Read"], "max_turns": 2, **extra}  # fmt: skip

    roster = {
        "org_providers": {"acme": ["free", "deepseek", "subscription"]},
        "providers": {"deepseek": {"prices": {}}},
        "agents": {
            "bad@acme": agent(provider="codex"),
            "deep@acme": agent(provider="deepseek", model="deepseek/ds"),
            "good@acme": agent(provider="subscription", model="claude-agent/sonnet"),
        },
    }
    (tmp_path / "roster.json").write_text(json.dumps(roster))
    monkeypatch.setattr(delegate, "ROSTER_PATH", tmp_path / "roster.json")
    monkeypatch.setattr(delegate, "SESSIONS_PATH", tmp_path / "sessions.json")
    monkeypatch.setattr(delegate, "DELEGATIONS_DIR", tmp_path / "d")
    monkeypatch.setattr(delegate, "LEDGER_PATH", tmp_path / "ledger")
    monkeypatch.setattr(delegate, "ACCOUNTS_ROOT", tmp_path / "accounts")
    monkeypatch.setattr(
        delegate.INSTANCE, "opencode_bin", lambda: Path("/bin/opencode")
    )
    monkeypatch.setattr(delegate, "check_gate_installed", lambda home, agent=None: None)
    monkeypatch.setattr(delegate, "check_provider_env", lambda: None)
    calls = []

    def fake_opencode(**kwargs):
        calls.append(kwargs)
        return RunResult(ok=True, text="ok", session_id="s1", subtype="success",
                         turns=1, cost_usd=None, exit_code=0, stderr_tail="")  # fmt: skip

    monkeypatch.setattr(delegate, "run_opencode", fake_opencode)
    return calls


def test_agent_whose_provider_is_not_in_its_org_list_is_refused(policy_run):
    with pytest.raises(
        delegate.DelegationError, match="not in org acme's provider list"
    ):
        delegate.delegate("bad@acme", "hi")
    assert policy_run == []


def test_agent_on_a_listed_non_subscription_provider_is_not_refused(policy_run):
    delegate.delegate("deep@acme", "hi")
    assert len(policy_run) == 1


def test_a_good_agent_is_unaffected_by_a_bad_one(policy_run):
    delegate.delegate("good@acme", "hi")
    assert len(policy_run) == 1


def test_provider_records_are_not_needed_for_the_list_check(policy_run, tmp_path):
    roster = json.loads((tmp_path / "roster.json").read_text())
    del roster["providers"]
    (tmp_path / "roster.json").write_text(json.dumps(roster))
    delegate.delegate("good@acme", "hi")
    assert len(policy_run) == 1


def test_roster_loader_still_loads_a_roster_that_breaks_the_policy(
    policy_run, tmp_path
):
    loaded = instance.read_roster(tmp_path / "roster.json")
    assert "bad@acme" in loaded["agents"]


# --[ names (addressing.py) ]---------------------------------------------------


@pytest.fixture
def named(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    for folder in ("acme/planning", "acme/vision-app", "personal/planning"):
        (root / folder).mkdir(parents=True)
    roster = {
        "agents": {
            "planner@acme": {
                "home": str(root / "acme/planning"),
                "org": "acme",
                "delegable": True,
            },
            "planner@personal": {
                "home": str(root / "personal/planning"),
                "org": "personal",
                "delegable": True,
            },
        }
    }
    monkeypatch.setattr(delegate.INSTANCE, "repo_root", lambda: root)
    return root, roster


def test_a_folder_name_resolves_to_its_roster_id(named):
    root, roster = named
    assert delegate.agent_id("acme/planning", roster) == "planner@acme"
    assert delegate.agent_id(str(root / "acme/planning"), roster) == "planner@acme"


def test_an_ambiguous_short_name_lists_the_candidates(named):
    _, roster = named
    with pytest.raises(
        delegate.DelegationError, match="planner@acme, planner@personal"
    ):
        delegate.agent_id("planning", roster)


def test_an_implicit_agent_is_refused_with_the_recruit_command(named):
    root, roster = named
    with pytest.raises(delegate.DelegationError) as err:
        delegate.agent_id("vision-app@acme", roster)
    assert "recruit.py" in str(err.value) and str(root / "acme/vision-app") in str(
        err.value
    )


def test_an_unknown_name_still_lists_the_valid_agents(named):
    _, roster = named
    with pytest.raises(
        delegate.DelegationError, match="Valid: planner@acme, planner@personal"
    ):
        delegate.agent_id("nobody", roster)
