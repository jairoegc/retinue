# Delegate routing for harness "opencode": the runner and binary lookup are
# faked, so no opencode process ever starts.

import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import delegate
import instance
from headless import RunResult

ENGINE = Path(__file__).resolve().parent.parent
PROVIDER_BLOCK = {"npm": "@ai-sdk/openai-compatible", "options": {"baseURL": "x"}}


def instance_with_bin(tmp_path, binary) -> instance.Instance:
    """A real instance whose instance.json names `binary` as opencode.bin."""
    copy = tmp_path / "instance-copy"
    shutil.copytree(ENGINE / "instance.example", copy)
    data = json.loads((copy / "instance.json").read_text())
    data["opencode"] = {"bin": str(binary)}
    (copy / "instance.json").write_text(json.dumps(data))
    return instance.Instance(copy)


def _result(**over) -> RunResult:
    fields = {
        "ok": True,
        "text": "the answer",
        "session_id": "oc-1",
        "subtype": "success",
        "turns": 2,
        "cost_usd": 0.01,
        "exit_code": 0,
        "stderr_tail": "",
    }
    fields.update(over)
    return RunResult(**fields)


@pytest.fixture
def env(monkeypatch, tmp_path):
    roster = {
        "org_providers": {"acme": ["free", "deepseek", "copilot", "subscription"]},
        "providers": {
            "deepseek": {
                "opencode": PROVIDER_BLOCK,
            }
        },
        "agents": {
            "oc@acme": {
                "role": "planner",
                "delegable": True,
                "home": str(tmp_path),
                "allowed_tools": ["Read"],
                "max_turns": 3,
                "org": "acme",
                "phone": False,
                "provider": "deepseek",
                "providers": ["deepseek", "subscription"],
                "harness": "opencode",
                "model": "deepseek/deepseek-chat",
            },
            "sub@acme": {
                "role": "planner",
                "delegable": True,
                "home": str(tmp_path),
                "allowed_tools": ["Read"],
                "max_turns": 3,
                "org": "acme",
                "provider": "subscription",
                "providers": ["subscription"],
                "harness": "opencode",
                "model": "claude-agent/opus",
            },
            "bad@acme": {
                "role": "planner",
                "delegable": True,
                "home": str(tmp_path),
                "allowed_tools": ["Read"],
                "max_turns": 3,
                "org": "acme",
                "provider": "subscription",
                "harness": "opencode",
                "model": "deepseek/deepseek-chat",
            },
            "cl@acme": {
                "role": "planner",
                "delegable": True,
                "home": str(tmp_path),
                "allowed_tools": ["Read"],
                "max_turns": 3,
                "org": "acme",
            },
        },
    }
    (tmp_path / "roster.json").write_text(json.dumps(roster))
    monkeypatch.setattr(delegate, "ROSTER_PATH", tmp_path / "roster.json")
    monkeypatch.setattr(delegate, "SESSIONS_PATH", tmp_path / "sessions.json")
    monkeypatch.setattr(delegate, "DELEGATIONS_DIR", tmp_path / "d")
    monkeypatch.setattr(delegate, "LEDGER_PATH", tmp_path / "ledger")
    monkeypatch.setattr(delegate, "check_gate_installed", lambda home, agent=None: None)
    monkeypatch.setattr(delegate, "check_provider_env", lambda: None)
    monkeypatch.setattr(delegate, "ACCOUNTS_ROOT", tmp_path / "accounts")
    monkeypatch.setattr(
        delegate.INSTANCE, "opencode_bin", lambda: Path("/bin/opencode")
    )
    seen = {"opencode_calls": []}

    def fake_opencode(**kwargs):
        seen["opencode_calls"].append(kwargs)
        return seen.get("result", _result())

    def fake_session_exists(session_id, account, config_file, binary, cwd):
        seen["asked_about_session"].append(
            {"session": session_id, "account": account, "cwd": cwd}
        )
        return seen.get("session_exists_result", True)

    monkeypatch.setattr(delegate, "run_opencode", fake_opencode)
    # A resume asks the account first; the fake answers yes unless a test
    # says the session is gone (False) or cannot be read (None).
    seen["asked_about_session"] = []
    monkeypatch.setattr(delegate, "session_exists", fake_session_exists)
    seen["tmp"] = tmp_path
    return seen


def _log(seen) -> list[dict]:
    rows = []
    for path in sorted((seen["tmp"] / "d").glob("*.jsonl")):
        rows += [json.loads(x) for x in path.read_text().splitlines()]
    return rows


def test_opencode_agent_reaches_the_runner_with_its_wiring(env):
    reply = delegate.delegate("oc@acme", "hi")
    (call,) = env["opencode_calls"]
    account = env["tmp"] / "accounts" / "deepseek-acme"
    assert call["model"] == "deepseek/deepseek-chat"
    assert call["account"] == account
    assert call["opencode_bin"] == "/bin/opencode"
    assert call["plugin_dir"] == delegate.OPENCODE_PLUGIN_DIR
    # The gate must know the run is delegated: no approvals, no drafts.
    assert call["delegated_env"] == delegate.DELEGATED_ENV
    assert call["spec"].prompt == f"{delegate.DELEGATION_NOTE}\n\nhi"
    assert call["spec"].env_set["RETINUE_AGENT"] == "oc@acme"
    assert call["spec"].env_set["RETINUE_RUN"].startswith("delegated-")
    assert call["spec"].cwd == env["tmp"]
    assert delegate.ROUTINE_ENV not in call["spec"].env_set
    assert call["spec"].env_drop == (delegate.ROUTINE_ENV,)
    config = json.loads(call["config_file"].read_text())
    # Only the agent's own provider, keyed by its OpenCode id.
    assert config["provider"] == {"deepseek": PROVIDER_BLOCK}
    assert "the answer" in reply


def test_opencode_routine_sets_retinue_routine_and_drops_inherited(env, monkeypatch):
    monkeypatch.setenv(delegate.ROUTINE_ENV, "inherited-routine")
    delegate.delegate("oc@acme", "hi", routine="nightly")
    (call,) = env["opencode_calls"]
    assert call["spec"].env_set[delegate.ROUTINE_ENV] == "nightly"
    assert "inherited-routine" not in str(call["spec"].env_set)


def test_a_run_from_an_org_that_shares_no_provider_is_refused(env, monkeypatch):
    monkeypatch.setattr(delegate.INSTANCE, "org_of", lambda cwd: "other")

    with pytest.raises(delegate.DelegationError, match="from org other"):
        delegate.delegate("oc@acme", "hi")

    assert env["opencode_calls"] == []


def test_opencode_run_carries_its_summoner(env):
    delegate.delegate("oc@acme", "hi")
    (call,) = env["opencode_calls"]
    expected = delegate.summoner_id(
        delegate.read_roster(delegate.ROSTER_PATH), Path.cwd()
    )
    assert call["spec"].env_set[delegate.SUMMONER_ENV] == expected


def test_opencode_run_names_the_agent_and_the_run_for_the_mailbox(env, monkeypatch):
    monkeypatch.setenv("RETINUE_AGENT", "spoofed@acme")
    delegate.delegate("oc@acme", "hi")
    delegate.delegate("oc@acme", "hi", routine="nightly")
    first, second = (call["spec"].env_set for call in env["opencode_calls"])
    assert first["RETINUE_AGENT"] == "oc@acme"
    assert first["RETINUE_RUN"].startswith("delegated-")
    assert second["RETINUE_RUN"].startswith("nightly-")
    assert [k for k in first if k.startswith("ANTHROPIC_")] == []


def test_opencode_run_carries_the_grants_that_apply_to_it(env, monkeypatch):
    records = [
        {"agent": "oc@acme", "path": "/any"},
        {"agent": "oc@acme", "path": "/weekly", "routine": "weekly"},
        {"agent": "other@acme", "path": "/other"},
    ]
    monkeypatch.setattr(delegate, "load_grants", lambda home: records)
    delegate.delegate("oc@acme", "hi")
    (call,) = env["opencode_calls"]
    assert call["spec"].add_dirs == ("/any",)


def test_opencode_run_may_read_the_roster_reads_paths(env, tmp_path):
    ref = tmp_path / "ref"
    ref.mkdir()
    roster = json.loads((tmp_path / "roster.json").read_text())
    roster["agents"]["oc@acme"]["reads"] = [
        str(ref),
        "Confluence",
        str(tmp_path / "missing"),
        str(tmp_path),
        str(ref),
    ]
    (tmp_path / "roster.json").write_text(json.dumps(roster))
    delegate.delegate("oc@acme", "hi")
    (call,) = env["opencode_calls"]
    assert call["spec"].read_dirs == (str(ref.resolve()),)


def test_opencode_routine_scoped_grant_joins_only_its_routine(env, monkeypatch):
    records = [
        {"agent": "oc@acme", "path": "/any"},
        {"agent": "oc@acme", "path": "/weekly", "routine": "weekly"},
    ]
    monkeypatch.setattr(delegate, "load_grants", lambda home: records)
    delegate.delegate("oc@acme", "hi", routine="weekly")
    (call,) = env["opencode_calls"]
    assert call["spec"].add_dirs == ("/any", "/weekly")
    delegate.delegate("oc@acme", "hi")
    assert env["opencode_calls"][-1]["spec"].add_dirs == ("/any",)


def test_opencode_run_allows_the_mailbox_and_knowledge(env):
    delegate.delegate("oc@acme", "hi")
    (call,) = env["opencode_calls"]
    tools = call["spec"].tools
    assert delegate.MAILBOX_TOOL in tools
    assert set(delegate.KNOWLEDGE_TOOLS) <= set(tools)
    assert "Read" in tools


def test_opencode_run_is_logged_and_stored_with_its_provider(env):
    delegate.delegate("oc@acme", "hi")
    assert _log(env)[-1]["agent"] == "oc@acme"
    assert _log(env)[-1]["error"] is None
    assert _log(env)[-1]["resumed"] is False
    stored = json.loads((env["tmp"] / "sessions.json").read_text())
    assert stored == {"oc@acme": {"session": "oc-1", "provider": "deepseek"}}


def test_resume_needs_a_stored_session(env):
    with pytest.raises(delegate.DelegationError, match="No stored session"):
        delegate.delegate("oc@acme", "hi", resume=True)
    assert env["opencode_calls"] == []


def test_resume_continues_the_same_account(env):
    (env["tmp"] / "sessions.json").write_text(
        json.dumps({"oc@acme": {"session": "oc-7", "provider": "deepseek"}})
    )
    delegate.delegate("oc@acme", "carry on", resume=True)
    (call,) = env["opencode_calls"]
    assert call["spec"].resume == "oc-7"
    assert call["model"] == "deepseek/deepseek-chat"
    assert call["account"] == env["tmp"] / "accounts" / "deepseek-acme"
    assert env["asked_about_session"][0]["session"] == "oc-7"
    assert _log(env)[-1]["resumed"] is True
    # The id stays stored as it was: a resume stores it again, same shape.
    stored = json.loads((env["tmp"] / "sessions.json").read_text())
    assert stored["oc@acme"] == {"session": "oc-1", "provider": "deepseek"}


def test_resume_refuses_a_provider_the_agent_cannot_reach(env):
    (env["tmp"] / "sessions.json").write_text(
        json.dumps({"oc@acme": {"session": "oc-7", "provider": "copilot"}})
    )
    with pytest.raises(delegate.DelegationError, match="copilot"):
        delegate.delegate("oc@acme", "hi", resume=True)
    assert env["opencode_calls"] == []


def test_resume_refuses_a_session_the_account_no_longer_holds(env):
    (env["tmp"] / "sessions.json").write_text(
        json.dumps({"oc@acme": {"session": "oc-7", "provider": "deepseek"}})
    )
    env["session_exists_result"] = False
    with pytest.raises(delegate.DelegationError, match="run fresh"):
        delegate.delegate("oc@acme", "hi", resume=True)
    assert env["opencode_calls"] == []


def test_resume_runs_when_the_session_cannot_be_confirmed(env):
    (env["tmp"] / "sessions.json").write_text(
        json.dumps({"oc@acme": {"session": "oc-7", "provider": "deepseek"}})
    )
    env["session_exists_result"] = None
    delegate.delegate("oc@acme", "hi", resume=True)
    assert env["opencode_calls"][0]["spec"].resume == "oc-7"


def test_a_record_without_harness_runs_on_opencode(env):
    delegate.delegate("cl@acme", "hi", model="deepseek/deepseek-chat")
    assert len(env["opencode_calls"]) == 1


def test_a_claude_harness_is_refused_before_any_run(env):
    roster = json.loads((env["tmp"] / "roster.json").read_text())
    roster["agents"]["cl@acme"]["harness"] = "claude"
    (env["tmp"] / "roster.json").write_text(json.dumps(roster))
    with pytest.raises(delegate.DelegationError, match="claude"):
        delegate.delegate("cl@acme", "hi")
    assert env["opencode_calls"] == []


def test_a_claude_alias_model_becomes_the_subscription_id(env):
    delegate.delegate("sub@acme", "hi", model="opus")
    (call,) = env["opencode_calls"]
    assert call["model"] == "claude-agent/opus"
    assert call["account"] == env["tmp"] / "accounts" / "subscription-acme"


def test_a_full_model_id_runs_once_when_its_provider_is_reachable(env):
    delegate.delegate("oc@acme", "hi", model="deepseek/deepseek-chat")
    (call,) = env["opencode_calls"]
    assert call["model"] == "deepseek/deepseek-chat"


def test_a_full_model_id_outside_the_providers_is_refused(env):
    with pytest.raises(delegate.DelegationError, match="cannot reach"):
        delegate.delegate("oc@acme", "hi", model="copilot/gpt-5")
    assert env["opencode_calls"] == []


def test_an_explicit_model_makes_one_attempt_only(env, monkeypatch):
    calls = []

    def failing(**kwargs):
        calls.append(kwargs)
        return _result(ok=False, text="", subtype=delegate.OC_ERROR)

    monkeypatch.setattr(delegate, "run_opencode", failing)
    with pytest.raises(delegate.DelegationError):
        delegate.delegate("oc@acme", "hi", model="deepseek/deepseek-chat")
    assert len(calls) == 1


def _with_tiers(env) -> None:
    # Two providers serve `standard`, so a retryable failure has somewhere to
    # go and a max-turns run visibly does not.
    path = env["tmp"] / "roster.json"
    roster = json.loads(path.read_text())
    roster["providers"]["deepseek"]["models"] = {"standard": ["deepseek/deepseek-chat"]}
    roster["providers"]["subscription"] = {
        "models": {"standard": ["claude-agent/sonnet"]}
    }
    path.write_text(json.dumps(roster))


def test_a_model_call_failure_fails_over_to_the_next_provider(env, monkeypatch):
    _with_tiers(env)
    calls = []

    def first_dies(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return _result(ok=False, text="", subtype=delegate.OC_ERROR)
        return _result(text="the second answered")

    monkeypatch.setattr(delegate, "run_opencode", first_dies)
    answer = delegate.delegate("oc@acme", "hi")
    assert "the second answered" in answer
    assert [call["account"].name for call in calls] == [
        "deepseek-acme",
        "subscription-acme",
    ]


def test_a_run_that_ended_on_its_step_limit_does_not_fail_over(env, monkeypatch):
    # max-turns is evidence about this run, not a dead provider: another
    # provider would spend the same steps on the same task.
    _with_tiers(env)
    calls = []

    def maxed_out(**kwargs):
        calls.append(kwargs)
        return _result(ok=False, text="", subtype="max-turns")

    monkeypatch.setattr(delegate, "run_opencode", maxed_out)
    with pytest.raises(delegate.DelegationError, match="max-turns"):
        delegate.delegate("oc@acme", "hi")
    assert len(calls) == 1


def test_a_model_on_resume_cannot_move_the_session_to_another_account(env):
    (env["tmp"] / "sessions.json").write_text(
        json.dumps({"oc@acme": {"session": "oc-7", "provider": "deepseek"}})
    )
    with pytest.raises(delegate.DelegationError, match="stored session"):
        delegate.delegate("oc@acme", "hi", resume=True, model="opus")
    assert env["opencode_calls"] == []


def test_missing_opencode_binary_is_a_clear_failure(env, monkeypatch):
    monkeypatch.setattr(delegate.INSTANCE, "opencode_bin", lambda: None)
    with pytest.raises(delegate.DelegationError) as caught:
        delegate.delegate("oc@acme", "hi")
    assert "opencode.bin" in str(caught.value)
    assert "PATH" in str(caught.value)
    assert env["opencode_calls"] == []


def test_the_instance_binary_reaches_the_runner_when_nothing_is_on_path(
    env, monkeypatch, tmp_path
):
    # The machine half of the bug: OpenCode only under a versioned folder, so
    # no `opencode` on PATH, while instance.json names it.
    binary = tmp_path / "versions/2.2.7/opencode"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing-here"))
    monkeypatch.setattr(delegate, "INSTANCE", instance_with_bin(tmp_path, binary))
    delegate.delegate("oc@acme", "hi")
    (call,) = env["opencode_calls"]
    assert call["opencode_bin"] == str(binary)


def test_a_configured_binary_that_is_wrong_is_refused_naming_it(
    env, monkeypatch, tmp_path
):
    monkeypatch.setattr(
        delegate, "INSTANCE", instance_with_bin(tmp_path, tmp_path / "gone")
    )
    with pytest.raises(delegate.DelegationError, match="gone"):
        delegate.delegate("oc@acme", "hi")
    assert env["opencode_calls"] == []


def test_gate_not_live_reports_its_reason_and_exits_non_zero(env, capsys, caplog):
    env["result"] = _result(
        ok=False, text="canary: plugin not loaded", subtype="gate-not-live"
    )
    assert delegate.main(["oc@acme", "hi"]) == 1
    assert "canary: plugin not loaded" in caplog.text
    assert _log(env)[-1]["error"] == "gate-not-live"


def test_subscription_agent_with_foreign_model_prefix_is_refused_before_any_run(
    env,
):
    with pytest.raises(delegate.DelegationError, match="claude-agent"):
        delegate.delegate("bad@acme", "hi")
    assert env["opencode_calls"] == []


def test_subscription_agent_gets_the_claude_agent_default_block(env, monkeypatch):
    # The roster has no `opencode` block for subscription, so the default
    # claude-agent block must reach prepare_account.
    roster = json.loads((env["tmp"] / "roster.json").read_text())
    roster["providers"]["subscription"] = {}
    roster["agents"]["oc@acme"]["provider"] = "subscription"
    roster["agents"]["oc@acme"]["model"] = "claude-agent/sonnet"
    (env["tmp"] / "roster.json").write_text(json.dumps(roster))
    seen = {}
    real = delegate.prepare_account

    def spy(
        account,
        instance_root,
        plugin_dir,
        provider_block,
        shared_config=(),
        websearch=None,
    ):
        seen["block"] = provider_block
        return real(account, instance_root, plugin_dir, provider_block)

    monkeypatch.setattr(delegate, "prepare_account", spy)
    delegate.delegate("oc@acme", "hi")
    assert seen["block"] == {
        "claude-agent": {"models": {"haiku": {}, "sonnet": {}, "opus": {}}}
    }


# --[ ledger and monthly limit ]------------------------------------------------

PRICES = {"models": {"deepseek-chat": {"input": 2, "output": 4}}}


def _configure(env, **record):
    path = env["tmp"] / "roster.json"
    roster = json.loads(path.read_text())
    roster["providers"]["deepseek"].update(record)
    path.write_text(json.dumps(roster))
    return env["tmp"] / "ledger"


def _entries(path) -> list[dict]:
    rows = []
    for month in sorted(path.glob("*.jsonl")):
        rows += [json.loads(x) for x in month.read_text().splitlines()]
    return rows


def test_priced_run_appends_an_entry_with_its_cost(env, monkeypatch):
    path = _configure(env, prices=PRICES)
    env["result"] = _result(cost_usd=0.25)
    delegate.delegate("oc@acme", "hi")
    (entry,) = _entries(path)
    assert entry["cost_usd"] == 0.25 and entry["priced"] is True
    assert entry["agent"] == "oc@acme" and entry["provider"] == "deepseek"
    assert entry["session_id"] == "oc-1" and entry["turns"] == 2


def test_unpriced_run_is_recorded_with_no_cost(env, monkeypatch):
    path = _configure(env)
    env["result"] = _result(cost_usd=0.0)
    delegate.delegate("oc@acme", "hi")
    (entry,) = _entries(path)
    assert entry["cost_usd"] is None and entry["priced"] is False


def test_failed_run_that_reached_the_model_is_recorded(env, monkeypatch):
    path = _configure(env, prices=PRICES)
    env["result"] = _result(ok=False, subtype="error", text="boom")
    with pytest.raises(delegate.DelegationError):
        delegate.delegate("oc@acme", "hi")
    assert len(_entries(path)) == 1


@pytest.mark.parametrize("subtype", ["gate-not-live", "not-started"])
def test_run_that_never_reached_the_model_writes_nothing(env, monkeypatch, subtype):
    path = _configure(env, prices=PRICES)
    env["result"] = _result(ok=False, subtype=subtype, text="no")
    with pytest.raises(delegate.DelegationError):
        delegate.delegate("oc@acme", "hi")
    assert not path.exists()


def test_run_at_the_limit_is_refused_before_any_runner_call(env, monkeypatch):
    path = _configure(env, prices=PRICES, monthly_limit_usd=1.0)
    env["result"] = _result(cost_usd=1.0)
    delegate.delegate("oc@acme", "hi")  # spends exactly the limit
    with pytest.raises(delegate.DelegationError, match="monthly limit"):
        delegate.delegate("oc@acme", "again")
    assert len(env["opencode_calls"]) == 1
    assert len(_entries(path)) == 1


def test_limit_with_an_unpriced_model_is_refused_before_any_runner_call(
    env, monkeypatch
):
    _configure(env, monthly_limit_usd=5)
    with pytest.raises(delegate.DelegationError, match="price"):
        delegate.delegate("oc@acme", "hi")
    assert env["opencode_calls"] == []


# --[ provider block for an agent's account ]-------------------------------


def test_provider_with_a_roster_block_is_keyed_by_its_opencode_id():
    roster = {"providers": {"deepseek": {"opencode": PROVIDER_BLOCK}}}
    assert delegate.agent_provider_block(roster, "deepseek") == {
        "deepseek": PROVIDER_BLOCK
    }


def test_provider_without_a_block_adds_no_empty_entry():
    roster = {"providers": {"opencode": {}}}
    assert delegate.agent_provider_block(roster, "opencode") == {}


def test_subscription_gets_the_claude_agent_default_block():
    block = delegate.agent_provider_block({"providers": {}}, "subscription")
    assert list(block) == ["claude-agent"]
    assert "haiku" in block["claude-agent"]["models"]
