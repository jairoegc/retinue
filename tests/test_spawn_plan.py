# ----------------------------------------------------------------------------
#  FILE     test_spawn_plan.py
#  PURPOSE  Prove the two verbs the OpenCode summon tool depends on: `plan`
#           decides without a server, `record` writes the registry line once.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     No roster file, no ledger file and no network: every test passes
#           what it needs and patches what would reach the disk.
# ----------------------------------------------------------------------------
"""Tests for spawn.py plan and record."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import spawn
from delegate import DelegationError


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "acme/planning").mkdir(parents=True)
    (root / "agents/chief").mkdir(parents=True)
    (root / "acme/vision-app").mkdir(parents=True)
    monkeypatch.setattr(spawn, "REPO_ROOT", root)
    monkeypatch.setattr(spawn, "INSTANCE_HOME", root / "agents/chief")
    monkeypatch.setattr(spawn, "SPAWNED_PATH", tmp_path / "shared-context/spawned.json")
    monkeypatch.setattr(spawn, "LEDGER_PATH", tmp_path / "ledger.jsonl")
    monkeypatch.setattr(spawn, "check_roster_agent", lambda roster, label: None)
    monkeypatch.setattr(spawn.ledger, "read", lambda path: [])
    monkeypatch.setattr(spawn.ledger, "check_budget", lambda *a, **k: None)
    return root


def roster(root: Path) -> dict:
    return {
        "agents": {
            "chief@personal": {"home": str(root / "agents/chief")},
            "planner@acme": {
                "home": str(root / "acme/planning"),
                "provider": "subscription",
                "model": "claude-agent/sonnet",
            },
        }
    }


# --[ plan ]-------------------------------------------------------------------


def test_plan_refuses_text_from_an_org_that_shares_no_provider(repo, monkeypatch):
    monkeypatch.setattr(spawn.INSTANCE, "org_of", lambda cwd: "other")
    data = roster(repo)
    data["org_providers"] = {"other": ["local"], "acme": ["subscription"]}

    answer = spawn.plan("planner@acme", "x", data, caller_dir=str(repo))

    assert not answer["allowed"]
    assert "from org other" in answer["reason"]


def test_plan_answers_every_field_for_an_agent(repo):
    answer = spawn.plan("planner@acme", "J2 review", roster(repo))
    assert answer["allowed"] is True
    assert answer["label"] == "planner@acme"
    assert answer["directory"] == str((repo / "acme/planning").resolve())
    assert answer["provider"] == "subscription"
    assert answer["model"] == "claude-agent/sonnet"
    assert answer["name"].endswith(": J2 review")
    assert answer["reason"] == ""


def test_plan_gives_a_subscription_agent_without_a_model_the_default(repo):
    bare = {"agents": {"planner@acme": {"home": str(repo / "acme/planning")}}}
    answer = spawn.plan("planner@acme", "x", bare)
    assert answer["allowed"] is True
    assert answer["model"] == "claude-agent/sonnet"


def test_plan_refuses_a_paid_agent_with_no_model(repo):
    bare = {
        "agents": {
            "planner@acme": {
                "home": str(repo / "acme/planning"),
                "provider": "deepseek",
            }
        }
    }
    answer = spawn.plan("planner@acme", "x", bare)
    assert answer["allowed"] is False
    assert "records no model" in answer["reason"]


def test_plan_for_a_plain_folder_defaults_to_the_subscription(repo):
    answer = spawn.plan(str(repo / "acme/vision-app"), "look", roster(repo))
    assert answer["allowed"] is True
    assert answer["label"] == "vision-app@acme"
    assert answer["model"] == "claude-agent/sonnet"


def test_plan_refuses_an_unknown_target(repo, tmp_path):
    answer = spawn.plan(str(tmp_path), "x", roster(repo))
    assert answer["allowed"] is False
    assert "not a folder under an org folder" in answer["reason"]


CALLER = "ses_caller1"


def test_plan_refuses_the_orchestrator_from_an_unknown_caller(repo, monkeypatch):
    monkeypatch.delenv(spawn.DELEGATED_ENV, raising=False)
    answer = spawn.plan("chief@personal", "x", roster(repo))
    assert answer["allowed"] is False
    assert "unknown" in answer["reason"]


def test_plan_lets_an_agent_session_summon_the_orchestrator(repo, monkeypatch):
    monkeypatch.delenv(spawn.DELEGATED_ENV, raising=False)
    answer = spawn.plan(
        "chief@personal", "twg missing", roster(repo),
        caller=CALLER, caller_dir=str(repo / "acme/planning"),
    )  # fmt: skip
    assert answer["allowed"] is True
    assert answer["directory"] == str((repo / "agents/chief").resolve())
    assert answer["name"].endswith("from planner@acme: twg missing")
    assert answer["needs_task"] is True
    assert "planner@acme" in answer["preamble"]
    assert "not by the operator" in answer["preamble"]


def test_plan_refuses_the_orchestrator_from_a_delegated_run(repo, monkeypatch):
    monkeypatch.setenv(spawn.DELEGATED_ENV, "1")
    answer = spawn.plan("chief@personal", "x", roster(repo), caller=CALLER)
    assert answer["allowed"] is False
    assert "delegated" in answer["reason"]


def test_plan_refuses_the_orchestrator_from_a_summoned_session(repo, monkeypatch):
    # The second hop of agent -> orchestrator -> agent -> orchestrator.
    monkeypatch.delenv(spawn.DELEGATED_ENV, raising=False)
    spawn.record(CALLER, "planner@acme: x", str(repo / "acme/planning"))
    answer = spawn.plan("chief@personal", "x", roster(repo), caller=CALLER)
    assert answer["allowed"] is False
    assert "loop" in answer["reason"]


def test_plan_of_an_ordinary_agent_carries_no_preamble(repo):
    answer = spawn.plan("planner@acme", "x", roster(repo))
    assert "preamble" not in answer and "needs_task" not in answer


# --[ approvals in agent-written text ]---------------------------------------


def test_defuse_breaks_every_approval_line_the_gate_would_read():
    import gate_pin

    gate_pin.require_gate()
    from record_approval import APPROVE_LINE

    text = "Please push.\napprove 495ec8762472\n  APPROVE 90910AE9C5F4  \nthanks"
    assert len(APPROVE_LINE.findall(text)) == 2
    defused = spawn.defuse_approvals(text)
    assert APPROVE_LINE.findall(defused) == []
    assert "495ec8762472" in defused and "Please push." in defused


def test_defuse_leaves_ordinary_text_and_none_alone():
    assert spawn.defuse_approvals(None) is None
    assert spawn.defuse_approvals("approve the plan") == "approve the plan"


def test_plan_turns_a_policy_refusal_into_an_answer(repo, monkeypatch):
    def refuse(*_):
        raise DelegationError("deepseek is not approved for acme")

    monkeypatch.setattr(spawn, "check_roster_agent", refuse)
    answer = spawn.plan("planner@acme", "x", roster(repo))
    assert answer["allowed"] is False
    assert "not approved" in answer["reason"]


def test_plan_turns_an_exhausted_budget_into_an_answer(repo, monkeypatch):
    monkeypatch.setattr(
        spawn.ledger, "check_budget", lambda *a, **k: "deepseek: month limit reached"
    )
    answer = spawn.plan("planner@acme", "x", roster(repo))
    assert answer["allowed"] is False
    assert "limit" in answer["reason"]


def test_plan_needs_no_server_and_no_credential(repo, monkeypatch):
    for name in ("OPENCODE_PASSWORD", "OPENCODE_SERVER_USERNAME"):
        monkeypatch.delenv(name, raising=False)
    assert spawn.plan("planner@acme", "x", roster(repo))["allowed"] is True


# --[ plan by tier ]-----------------------------------------------------------


def tiered(root: Path, models: dict | None = None) -> dict:
    return {
        "org_providers": {"acme": ["subscription"]},
        "providers": {
            "subscription": {
                "models": models
                or {"smart": ["opus"], "standard": ["sonnet"], "fast": ["haiku"]}
            }
        },
        "agents": {
            "planner@acme": {
                "home": str(root / "acme/planning"),
                "org": "acme",
                "provider": "subscription",
            },
            "tiered@acme": {
                "home": str(root / "acme/planning"),
                "org": "acme",
                "provider": "subscription",
                "tier": "fast",
            },
        },
    }  # fmt: skip


def test_plan_reports_the_tier_and_the_model_it_chose(repo):
    answer = spawn.plan("planner@acme", "x", tiered(repo), tier="smart")
    assert answer["allowed"] is True
    assert answer["tier"] == "smart"
    assert answer["provider"] == "subscription"
    assert answer["model"] == "claude-agent/opus"


def test_plan_uses_the_agents_own_tier_when_none_is_passed(repo):
    answer = spawn.plan("tiered@acme", "x", tiered(repo))
    assert answer["tier"] == "fast" and answer["model"] == "claude-agent/haiku"


def test_plan_without_tiers_reports_no_tier_and_keeps_the_recorded_model(repo):
    answer = spawn.plan("planner@acme", "x", roster(repo))
    assert answer["tier"] is None and answer["model"] == "claude-agent/sonnet"


def test_plan_refuses_a_tier_no_listed_provider_serves(repo):
    answer = spawn.plan(
        "planner@acme", "x", tiered(repo, {"standard": ["sonnet"]}), tier="smart"
    )
    assert answer["allowed"] is False
    assert "smart" in answer["reason"] and "acme" in answer["reason"]


def test_plan_skips_a_provider_the_budget_refuses(repo, monkeypatch):
    roster = tiered(repo)
    roster["org_providers"]["acme"] = ["deepseek", "subscription"]
    roster["providers"]["deepseek"] = {"models": {"standard": ["ds-flash"]}}
    monkeypatch.setattr(
        spawn.ledger,
        "check_budget",
        lambda *a, **k: (
            "deepseek reached its monthly limit" if a[2] == "deepseek" else None
        ),
    )
    answer = spawn.plan("planner@acme", "x", roster, tier="standard")
    assert answer["provider"] == "subscription"
    assert answer["model"] == "claude-agent/sonnet"


# --[ record ]-----------------------------------------------------------------


def test_record_writes_the_registry_line_once(repo):
    first = spawn.record("ses_abc123", "planner@acme: x", str(repo / "acme/planning"))
    assert first is True
    written = json.loads(spawn.SPAWNED_PATH.read_text())
    assert written["ses_abc123"]["name"] == "planner@acme: x"
    assert Path(written["ses_abc123"]["cwd"]) == (repo / "acme/planning").resolve()
    opened_at = written["ses_abc123"]["opened_at"]

    assert spawn.record("ses_abc123", "other", str(repo / "acme/planning")) is False
    again = json.loads(spawn.SPAWNED_PATH.read_text())
    assert again["ses_abc123"]["name"] == "planner@acme: x"
    assert again["ses_abc123"]["opened_at"] == opened_at


def test_record_names_the_front_end_thread(repo, tmp_path, monkeypatch):
    import front_end

    monkeypatch.setattr(front_end, "STATE_DIR", tmp_path / "fe")
    monkeypatch.setattr(front_end, "THREADS_FILE", tmp_path / "fe/threads.json")
    front_end._write_threads({"ses_thr123": "thr_7"})
    spawn.record("ses_thr123", "planner@acme: x", str(repo / "acme/planning"))
    spawn.record("ses_abc123", "planner@acme: y", str(repo / "acme/planning"))
    written = json.loads(spawn.SPAWNED_PATH.read_text())
    assert written["ses_thr123"]["front_end"] == "t3code"
    assert written["ses_thr123"]["thread_id"] == "thr_7"
    assert "thread_id" not in written["ses_abc123"]


def test_record_refuses_something_that_is_not_a_session_id(repo):
    with pytest.raises(DelegationError, match="not an OpenCode session id"):
        spawn.record("../../etc", "x", str(repo / "acme/planning"))


def test_record_refuses_a_folder_that_does_not_exist(repo, tmp_path):
    with pytest.raises(DelegationError, match="not a directory"):
        spawn.record("ses_abc123", "x", str(tmp_path / "nowhere"))


def test_ours_and_forget_round_trip(repo):
    assert spawn.ours("ses_abc123") is False
    spawn.record("ses_abc123", "Plan@acme: x", str(repo / "acme/planning"))
    assert spawn.ours("ses_abc123") is True
    assert spawn.forget("ses_abc123") is True
    assert spawn.ours("ses_abc123") is False
    assert spawn.forget("ses_abc123") is False


# --[ 2.1 registry identity ]--------------------------------------------------


def test_record_stores_the_roster_agent_and_its_org(repo):
    spawn.record("ses_abc123", "Plan: x", str(repo / "acme/planning"),
                 agent="planner@acme", org="acme")  # fmt: skip
    line = json.loads(spawn.SPAWNED_PATH.read_text())["ses_abc123"]
    assert line["agent"] == "planner@acme" and line["org"] == "acme"


def test_record_of_a_plain_folder_stores_no_agent(repo):
    spawn.record("ses_abc123", "x", str(repo / "acme/vision-app"), agent="", org="acme")
    line = json.loads(spawn.SPAWNED_PATH.read_text())["ses_abc123"]
    assert line["agent"] == "" and line["org"] == "acme"


def test_agent_and_org_books_a_roster_id_and_never_a_label(repo):
    assert spawn.agent_and_org("planner@acme", roster(repo)) == ("planner@acme", "acme")
    assert spawn.agent_and_org("Plan@acme", roster(repo)) == ("", "acme")


# --[ sessions opened by mail ]-----------------------------------------------


def test_plan_for_mail_titles_the_session_by_its_thread(repo):
    answer = spawn.plan("acme/vision-app", "ignored", roster(repo), mail_thread=7)
    assert answer["allowed"] is True
    assert answer["label"] == "vision-app@acme"
    assert answer["name"].endswith(": mail t-7")
    assert "preamble" not in answer


def test_plan_for_mail_may_open_the_orchestrator_without_a_caller(repo, monkeypatch):
    # A blocker for the orchestrator opens its session even from a routine.
    monkeypatch.setenv(spawn.DELEGATED_ENV, "1")
    answer = spawn.plan(
        "chief@personal", "x", roster(repo), mail_thread=3, sender="planner@acme"
    )
    assert answer["allowed"] is True
    assert answer["name"].endswith("from planner@acme: mail t-3")
    assert "preamble" not in answer and "needs_task" not in answer


def test_record_keeps_the_mail_thread(repo):
    spawn.record("ses_mail1", "x: mail t-3", str(repo / "acme/planning"), mail_thread=3)
    written = json.loads(spawn.SPAWNED_PATH.read_text())
    assert written["ses_mail1"]["mail_thread"] == 3
    spawn.record("ses_plain", "x: y", str(repo / "acme/planning"))
    assert "mail_thread" not in json.loads(spawn.SPAWNED_PATH.read_text())["ses_plain"]


def test_plan_skips_a_provider_whose_health_check_fails_and_says_so(repo, caplog):
    import socket

    import provider_health

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    loaded = tiered(repo)
    loaded["org_providers"]["acme"] = ["local", "subscription"]
    loaded["providers"]["local"] = {
        "models": {"fast": ["gpt-oss-20b"]},
        "health": {"url": f"http://127.0.0.1:{port}/health"},
    }
    provider_health.clear_cache()
    caplog.set_level("INFO", logger="spawn")
    answer = spawn.plan("tiered@acme", "x", loaded)
    provider_health.clear_cache()
    assert answer["allowed"] is True
    assert answer["model"] == "claude-agent/haiku"
    assert "skipping local/fast/gpt-oss-20b" in caplog.text
    assert "local health check failed" in caplog.text
