# ----------------------------------------------------------------------------
#  FILE     test_delegate_tiers.py
#  PURPOSE  Prove a delegation picks its model by tier, inside the org's
#           provider order, and says which one it picked.
#  PART OF  retinue
#  CREATED  2026-11-14
# ----------------------------------------------------------------------------
#  READ     The runner is faked; no opencode, no network. The
#           ledger and roster are real files under tmp_path.
# ----------------------------------------------------------------------------

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import delegate
from headless import RunResult

BLOCK = {"npm": "@ai-sdk/openai-compatible", "options": {"baseURL": "x"}}
PRICES = {"models": {"ds-flash": {"input": 1, "output": 2}}}


def result(**over) -> RunResult:
    fields = {
        "ok": True,
        "text": "the answer",
        "session_id": "s1",
        "subtype": "success",
        "turns": 2,
        "cost_usd": 0.01,
        "exit_code": 0,
        "stderr_tail": "",
    }
    fields.update(over)
    return RunResult(**fields)


def agent(**extra) -> dict:
    base = {
        "role": "planner",
        "delegable": True,
        "allowed_tools": ["Read"],
        "max_turns": 3,
        "org": "acme",
    }
    return base | extra


def roster(tmp: Path) -> dict:
    return {
        # deepseek first: the tier walk must respect the org's own order.
        "org_providers": {"acme": ["deepseek", "free", "subscription"]},
        "providers": {
            "deepseek": {
                "opencode": BLOCK,
                "prices": PRICES,
                "monthly_limit_usd": 5,
                "models": {
                    "smart": ["ds-pro"],
                    "standard": ["ds-flash"],
                    "fast": ["ds-flash"],
                },
            },
            "free": {
                "models": {"standard": ["free-a"], "fast": ["free-fast"]},
            },
            "subscription": {
                "models": {"smart": ["opus"], "standard": ["sonnet"], "fast": ["haiku"]},
            },
        },
        "agents": {
            # No harness and no provider list: OpenCode, on the subscription.
            "sub@acme": agent(home=str(tmp), providers=["subscription"]),
            "smart@acme": agent(home=str(tmp), tier="smart", providers=["subscription"]),
            "oc@acme": agent(
                home=str(tmp),
                provider="deepseek",
                harness="opencode",
                model="deepseek/deepseek-chat",
            ),
            # Like the gate: a narrowed order and no model field.
            "narrow@acme": agent(
                home=str(tmp),
                provider="free",
                harness="opencode",
                providers=["free", "deepseek"],
            ),
        },
    }  # fmt: skip


@pytest.fixture
def world(monkeypatch, tmp_path):
    (tmp_path / "roster.json").write_text(json.dumps(roster(tmp_path)))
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
    seen = {"opencode": []}

    def fake_opencode(**kwargs):
        seen["opencode"].append(kwargs)
        queued = seen.get("results")
        if queued:
            return queued.pop(0)
        return result()

    monkeypatch.setattr(delegate, "run_opencode", fake_opencode)
    seen["tmp"] = tmp_path
    return seen


def spend(amount: float, provider: str = "deepseek") -> dict:
    # A priced entry this month, so the limit is reached honestly.
    return {
        "ts": datetime.now(delegate.INSTANCE.timezone()).isoformat(),
        "agent": "a@acme",
        "org": "acme",
        "provider": provider,
        "model": f"{provider}/ds-flash",
        "tier": None,
        "session_id": "s",
        "turns": 1,
        "cost_usd": amount,
        "priced": True,
    }


def at_the_limit(world) -> None:
    path = world["tmp"] / "ledger.jsonl"
    path.write_text(json.dumps(spend(5.0)) + "\n")


# --[ the subscription ]--------------------------------------------------------


def test_a_subscription_agent_gets_its_orgs_subscription_model(world, caplog):
    caplog.set_level("INFO", logger="delegate")
    reply = delegate.delegate("sub@acme", "hi")
    (call,) = world["opencode"]
    assert call["model"] == "claude-agent/sonnet"
    assert "subscription/standard/sonnet" in caplog.text
    assert "model subscription/standard/sonnet" in reply


def delegations(world) -> list:
    rows = []
    for path in sorted((world["tmp"] / "d").glob("*.jsonl")):
        rows += [json.loads(line) for line in path.read_text().splitlines()]
    return rows


def test_the_delegation_log_names_where_each_run_ran(world):
    delegate.delegate("sub@acme", "hi", tier="fast")
    delegate.delegate("oc@acme", "hi", tier="standard")
    assert [d["ran_on"] for d in delegations(world)] == [
        "subscription/fast/haiku",
        "deepseek/standard/ds-flash",
    ]


def test_the_agents_own_tier_is_the_default(world):
    delegate.delegate("smart@acme", "hi")
    assert world["opencode"][0]["model"] == "claude-agent/opus"


def test_a_tier_passed_for_this_run_wins_over_the_agents(world):
    delegate.delegate("sub@acme", "hi", tier="fast")
    assert world["opencode"][0]["model"] == "claude-agent/haiku"


def test_the_walk_skips_providers_outside_the_agents_list(world):
    # deepseek is first in the org's order, but the agent lists only the
    # subscription; a DeepSeek model id would not run there.
    delegate.delegate("sub@acme", "hi", tier="smart")
    assert world["opencode"][0]["model"] == "claude-agent/opus"


def test_an_explicit_model_still_wins(world):
    delegate.delegate("sub@acme", "hi", model="haiku")
    assert world["opencode"][0]["model"] == "claude-agent/haiku"


def test_an_explicit_model_from_a_provider_outside_the_org_is_refused(world):
    with pytest.raises(delegate.DelegationError, match="deepseek"):
        delegate.delegate("sub@acme", "hi", model="deepseek/ds-pro")
    assert world["opencode"] == []


def test_an_org_with_no_model_for_the_tier_is_refused_naming_it(world):
    roster_path = world["tmp"] / "roster.json"
    loaded = json.loads(roster_path.read_text())
    loaded["providers"]["subscription"]["models"] = {"standard": ["sonnet"]}
    roster_path.write_text(json.dumps(loaded))
    with pytest.raises(delegate.DelegationError, match="no smart model"):
        delegate.delegate("sub@acme", "hi", tier="smart")
    assert world["opencode"] == []


# --[ the opencode harness ]----------------------------------------------------


def test_an_opencode_agent_runs_on_the_first_provider_in_the_order(world):
    delegate.delegate("oc@acme", "hi")
    (call,) = world["opencode"]
    assert call["model"] == "deepseek/ds-flash"


def test_an_opencode_run_ledgers_its_tier(world):
    delegate.delegate("oc@acme", "hi")
    (entry,) = [
        json.loads(line)
        for month in sorted((world["tmp"] / "ledger").glob("*.jsonl"))
        for line in month.read_text().splitlines()
    ]
    assert entry["tier"] == "standard"
    assert entry["provider"] == "deepseek" and entry["model"] == "deepseek/ds-flash"


def test_an_exhausted_provider_is_skipped_to_the_next_in_the_order(world):
    at_the_limit(world)
    delegate.delegate("oc@acme", "hi")
    (call,) = world["opencode"]
    assert call["model"] == "opencode/free-a"
    assert call["account"] == world["tmp"] / "accounts" / "free-acme"


def stopped_health(world) -> None:
    # deepseek gets a health record pointing at a port nobody listens on.
    import socket

    import provider_health

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    roster_path = world["tmp"] / "roster.json"
    loaded = json.loads(roster_path.read_text())
    loaded["providers"]["deepseek"]["health"] = {
        "url": f"http://127.0.0.1:{port}/health",
        "ready": {"maintenance": "serving"},
    }
    roster_path.write_text(json.dumps(loaded))
    provider_health.clear_cache()


def test_a_provider_whose_health_check_fails_is_skipped_and_said(world, caplog):
    stopped_health(world)
    caplog.set_level("INFO", logger="delegate")
    delegate.delegate("oc@acme", "hi", tier="fast")
    (call,) = world["opencode"]
    assert call["model"] == "opencode/free-fast"
    assert "deepseek health check failed" in caplog.text


def test_an_exhausted_order_refuses_naming_the_provider(world):
    at_the_limit(world)
    roster_path = world["tmp"] / "roster.json"
    loaded = json.loads(roster_path.read_text())
    loaded["org_providers"]["acme"] = ["deepseek"]
    roster_path.write_text(json.dumps(loaded))
    with pytest.raises(delegate.DelegationError, match="monthly limit"):
        delegate.delegate("oc@acme", "hi")
    assert world["opencode"] == []


def test_an_agents_provider_list_decides_its_order(world):
    # The org lists deepseek first; this agent names free first, so free runs.
    delegate.delegate("narrow@acme", "hi")
    (call,) = world["opencode"]
    assert call["model"] == "opencode/free-a"


def test_an_agent_with_a_provider_list_needs_no_model_field(world):
    reply = delegate.delegate("narrow@acme", "hi")
    assert "model free/standard/free-a" in reply


def test_a_provider_list_never_reaches_outside_the_orgs(world):
    roster_path = world["tmp"] / "roster.json"
    loaded = json.loads(roster_path.read_text())
    loaded["agents"]["narrow@acme"]["providers"] = ["free", "subscription", "codex"]
    roster_path.write_text(json.dumps(loaded))
    with pytest.raises(delegate.DelegationError, match="codex"):
        delegate.delegate("narrow@acme", "hi")
    assert world["opencode"] == []


# --[ failover ]----------------------------------------------------------------

FAILED = {"ok": False, "text": "boom", "session_id": "s", "turns": 1,
          "cost_usd": 0.0, "exit_code": 1, "stderr_tail": ""}  # fmt: skip


def test_a_final_failure_says_what_the_provider_said(world):
    failed = FAILED | {"subtype": "error_max_turns", "error_detail": "login expired"}
    world["results"] = [result(**failed)]
    with pytest.raises(delegate.DelegationError, match="boom; login expired"):
        delegate.delegate("narrow@acme", "hi")


def test_a_provider_failure_falls_over_to_the_next_provider(world):
    world["results"] = [result(**FAILED | {"subtype": "error"}), result()]
    reply = delegate.delegate("narrow@acme", "hi")
    assert [c["model"] for c in world["opencode"]] == [
        "opencode/free-a",
        "deepseek/ds-flash",
    ]
    assert "the answer" in reply


def test_the_fallback_answer_names_the_model_that_ran(world):
    world["results"] = [result(**FAILED | {"subtype": "no-json"}), result()]
    reply = delegate.delegate("narrow@acme", "hi")
    assert "model deepseek/standard/ds-flash" in reply


def test_a_gate_not_live_failure_does_not_fall_over(world):
    world["results"] = [
        result(**FAILED | {"subtype": "gate-not-live", "text": "no plugin"})
    ]
    with pytest.raises(delegate.DelegationError, match="gate-not-live"):
        delegate.delegate("narrow@acme", "hi")
    assert len(world["opencode"]) == 1


@pytest.mark.parametrize("subtype", ["not-started", "timeout"])
def test_a_local_failure_does_not_fall_over(world, subtype):
    world["results"] = [result(**FAILED | {"subtype": subtype})]
    with pytest.raises(delegate.DelegationError):
        delegate.delegate("narrow@acme", "hi")
    assert len(world["opencode"]) == 1


STOP_ERRORS = [
    "This model's maximum context length is 128000 tokens",
    "context_length_exceeded",
    "prompt is too long: 210000 tokens > 200000 maximum",
    "Request too large: too many tokens",
    'status 400: {"type":"invalid_request_error","message":"tools.0: bad"}',
    "Invalid request: unknown field",
    "Output blocked by content policy",
    "The response was filtered due to the safety system",
]
FAILOVER_ERRORS = [
    "You exceeded your current quota, please check your plan",
    "Insufficient Balance",
    "Your credit balance is too low to access the API",
    "status 402: Payment Required",
    "status 401: invalid x-api-key",
    "status 403: Forbidden",
    "Rate limit reached for requests",
    "status 429: Too Many Requests",
    # A rate limit worded like a context error is still the provider's.
    "429 Too Many Requests: too many tokens per minute",
    "Rate limit reached: too many tokens per min (TPM)",
    "Overloaded",
    "status 529",
    "status 503: Service Unavailable",
    "status 500: internal server error",
    "Bad gateway",
]


@pytest.mark.parametrize("text", STOP_ERRORS)
def test_errors_another_provider_cannot_fix_are_stop(text):
    assert delegate.classify_provider_error(text) == "stop"


@pytest.mark.parametrize("text", FAILOVER_ERRORS)
def test_errors_another_provider_may_not_have_fail_over(text):
    assert delegate.classify_provider_error(text) == "failover"


@pytest.mark.parametrize(
    "text",
    ["", "boom", "something odd happened", "connect ECONNREFUSED: connection refused"],
)
def test_an_unrecognised_error_is_unknown(text):
    assert delegate.classify_provider_error(text) == "unknown"


def test_a_billing_error_sent_as_a_bad_request_still_fails_over():
    text = 'status 400: {"type":"invalid_request_error","message":"Your credit balance is too low"}'
    assert delegate.classify_provider_error(text) == "failover"


def test_a_context_error_sent_as_a_server_error_still_stops():
    assert (
        delegate.classify_provider_error("status 500: context length exceeded")
        == "stop"
    )


def test_numbers_that_are_not_status_codes_do_not_classify():
    assert delegate.classify_provider_error("read 503 files then broke") == "unknown"


@pytest.mark.parametrize("field", ["error_detail", "stderr_tail"])
def test_a_context_length_error_stops_without_another_provider(world, field):
    failed = result(
        **FAILED | {"subtype": "error", field: "maximum context length exceeded"}
    )
    world["results"] = [failed, result()]
    with pytest.raises(delegate.DelegationError, match="context length"):
        delegate.delegate("narrow@acme", "hi")
    assert len(world["opencode"]) == 1


def test_a_quota_error_tries_the_next_provider(world):
    world["results"] = [
        result(**FAILED | {"subtype": "error", "error_detail": "insufficient_quota"}),
        result(),
    ]
    assert "the answer" in delegate.delegate("narrow@acme", "hi")
    assert len(world["opencode"]) == 2


def test_the_error_class_is_logged(world, caplog):
    world["results"] = [
        result(**FAILED | {"subtype": "error", "error_detail": "status 429"}),
        result(),
    ]
    with caplog.at_level("INFO", logger="delegate"):
        delegate.delegate("narrow@acme", "hi")
    assert "failover" in caplog.text


def test_a_partial_answer_is_not_read_for_the_error_class(world):
    # The model's own words may mention a rate limit; only the error counts.
    failed = result(
        **FAILED
        | {
            "subtype": "error",
            "text": "the context length of this essay",
            "error_detail": "status 503",
        }
    )
    world["results"] = [failed, result()]
    assert "the answer" in delegate.delegate("narrow@acme", "hi")


def test_every_provider_failing_names_each_attempt(world):
    world["results"] = [
        result(**FAILED | {"subtype": "error"}),
        result(**FAILED | {"subtype": "no-text"}),
    ]
    with pytest.raises(delegate.DelegationError, match="free.*deepseek"):
        delegate.delegate("narrow@acme", "hi")
    assert len(world["opencode"]) == 2


def test_every_attempt_that_reached_the_model_is_ledgered(world):
    world["results"] = [result(**FAILED | {"subtype": "error"}), result()]
    delegate.delegate("narrow@acme", "hi")
    entries = [
        json.loads(line)
        for month in sorted((world["tmp"] / "ledger").glob("*.jsonl"))
        for line in month.read_text().splitlines()
    ]
    assert [entry["provider"] for entry in entries] == ["free", "deepseek"]
    assert [entry["tier"] for entry in entries] == ["standard", "standard"]


def test_every_attempt_is_logged_with_its_outcome(world):
    world["results"] = [result(**FAILED | {"subtype": "error"}), result()]
    delegate.delegate("narrow@acme", "hi")
    assert [d["ran_on"] for d in delegations(world)] == [
        "free/standard/free-a",
        "deepseek/standard/ds-flash",
    ]
    assert [d["error"] for d in delegations(world)] == ["error", None]


def test_at_most_three_providers_are_attempted(world, monkeypatch):
    monkeypatch.setattr(delegate, "MAX_PROVIDER_ATTEMPTS", 2)
    roster_path = world["tmp"] / "roster.json"
    loaded = json.loads(roster_path.read_text())
    loaded["agents"]["narrow@acme"]["providers"] = [
        "free",
        "deepseek",
        "subscription",
    ]
    loaded["providers"]["deepseek"]["models"]["standard"] = ["ds-flash", "ds-two"]
    roster_path.write_text(json.dumps(loaded))
    world["results"] = [result(**FAILED | {"subtype": "error"})] * 3
    with pytest.raises(delegate.DelegationError):
        delegate.delegate("narrow@acme", "hi")
    # One model per provider, and the cap stops before subscription.
    assert [c["model"] for c in world["opencode"]] == [
        "opencode/free-a",
        "deepseek/ds-flash",
    ]


def test_an_opencode_agent_with_no_model_and_no_tiers_is_refused(world):
    roster_path = world["tmp"] / "roster.json"
    loaded = json.loads(roster_path.read_text())
    for record in loaded["providers"].values():
        record.pop("models", None)
    roster_path.write_text(json.dumps(loaded))
    with pytest.raises(delegate.DelegationError, match="no model"):
        delegate.delegate("narrow@acme", "hi")
    assert world["opencode"] == []


# --[ the command line ]--------------------------------------------------------


def test_the_tier_flag_reaches_the_run(world):
    assert delegate.main(["sub@acme", "hi", "--tier", "fast"]) == 0
    assert world["opencode"][0]["model"] == "claude-agent/haiku"


def test_a_tier_flag_without_a_value_is_a_usage_error(world):
    assert delegate.main(["sub@acme", "hi", "--tier"]) == 2
    assert world["opencode"] == []


# --[ the task a delegation serves ]-------------------------------------------


def ledgered(world) -> list:
    return [
        json.loads(line)
        for month in sorted((world["tmp"] / "ledger").glob("*.jsonl"))
        for line in month.read_text().splitlines()
    ]


def test_a_delegation_inherits_the_task_of_the_session_that_started_it(
    world, monkeypatch
):
    monkeypatch.setenv(delegate.TASK_ENV, "task-5")
    delegate.delegate("oc@acme", "hi")
    (entry,) = ledgered(world)
    assert entry["task"] == "task-5"
    # and hands it on to the run, for a delegation it starts in turn
    (call,) = world["opencode"]
    assert call["spec"].env_set[delegate.TASK_ENV] == "task-5"


def test_an_explicit_task_wins_over_the_inherited_one(world, monkeypatch):
    monkeypatch.setenv(delegate.TASK_ENV, "task-5")
    delegate.delegate("oc@acme", "hi", task="t-9")
    (entry,) = ledgered(world)
    assert entry["task"] == "task-9"


def test_without_a_task_anywhere_the_row_is_untagged(world, monkeypatch):
    monkeypatch.delenv(delegate.TASK_ENV, raising=False)
    delegate.delegate("oc@acme", "hi")
    (entry,) = ledgered(world)
    assert entry["task"] is None
    (call,) = world["opencode"]
    assert delegate.TASK_ENV not in call["spec"].env_set


def test_a_subscription_run_carries_the_inherited_task_too(world, monkeypatch):
    monkeypatch.setenv(delegate.TASK_ENV, "7")
    delegate.delegate("sub@acme", "hi")
    (call,) = world["opencode"]
    spec = call["spec"]
    assert spec.env_set[delegate.TASK_ENV] == "task-7"


# --[ failure detail ]-----------------------------------------------------------


def test_the_log_line_carries_the_trimmed_error_detail(world, caplog):
    world["results"] = [
        result(
            **FAILED | {"subtype": "error", "error_detail": "status 429 " + "x" * 600}
        ),
        result(),
    ]
    with caplog.at_level("INFO", logger="delegate"):
        delegate.delegate("narrow@acme", "hi")
    line = next(
        r.getMessage() for r in caplog.records if "error class" in r.getMessage()
    )
    assert "detail: status 429" in line
    assert len(line) < 500


def test_the_exhausted_error_names_why_each_provider_failed(world):
    world["results"] = [
        result(
            **FAILED | {"subtype": "error", "error_detail": "status 503 Overloaded"}
        ),
        result(**FAILED | {"subtype": "error", "error_detail": "status 429 slow down"}),
        result(**FAILED | {"subtype": "error", "error_detail": "status 500 oops"}),
    ]
    with pytest.raises(delegate.DelegationError, match="every provider") as info:
        delegate.delegate("narrow@acme", "hi")
    assert "status 503 Overloaded" in str(info.value)


def test_failure_summary_trims_and_masks_secrets():
    text = "boom sk-abcdefghijklmnop api_key=hunter2 Bearer abcdefghijkl " + "y" * 500
    out = delegate.failure_summary(text)
    assert "sk-abcdefghijklmnop" not in out
    assert "hunter2" not in out
    assert "abcdefghijkl" not in out
    assert len(out) <= delegate.DETAIL_CHARS + 3


def test_failure_summary_of_nothing_is_empty():
    assert delegate.failure_summary("") == ""


@pytest.mark.parametrize(
    "detail", ["Authentication Fails (governor)", "Model unavailable: github-copilot/x"]
)
def test_a_login_looking_error_names_the_account_to_log_in(detail):
    hint = delegate.login_hint(detail, "deepseek", "acme")
    assert "deepseek-acme" in hint and "login" in hint


def test_other_errors_and_the_subscription_get_no_login_hint():
    assert delegate.login_hint("status 503", "deepseek", "acme") == ""
    assert delegate.login_hint("Authentication Fails", "subscription", "acme") == ""
