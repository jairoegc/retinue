# Harness rules (opencode-headless D2b): one mutation per test on a clean
# agent record, so each test names the rule it breaks.

import provider_policy
import pytest

ORGS = ("alpha",)
ORDER = ["free", "deepseek", "codex", "copilot", "subscription"]


def _roster(**agent_fields) -> dict:
    agent = {"org": "alpha", "phone": False, "provider": "deepseek"}
    agent.update(agent_fields)
    return {
        "org_providers": {"alpha": list(ORDER)},
        "agents": {"dev@alpha": agent},
    }


def _messages(**agent_fields) -> list[str]:
    found = provider_policy.agent_problems(_roster(**agent_fields), "dev@alpha", ORGS)
    return [problem.message for problem in found]


def test_valid_opencode_agent_has_no_problems():
    assert _messages(harness="opencode", model="deepseek/deepseek-chat") == []


def test_record_without_harness_or_model_is_unchanged():
    assert _messages() == []


def test_unknown_harness_is_reported_with_its_value():
    messages = _messages(harness="aider")
    assert len(messages) == 1
    assert "dev@alpha" in messages[0] and "aider" in messages[0]


def test_claude_harness_is_refused():
    messages = _messages(harness="claude", model="opus")
    assert len(messages) == 1 and "retired" in messages[0]


def test_model_alone_is_clean():
    assert _messages(model="deepseek/deepseek-chat") == []


def test_a_bare_alias_without_harness_is_reported_like_opencode():
    messages = _messages(model="opus")
    assert len(messages) == 1 and "deepseek/<model>" in messages[0]


def test_opencode_without_model_is_reported():
    messages = _messages(harness="opencode")
    assert len(messages) == 1 and "model" in messages[0]


def test_opencode_with_empty_model_is_reported():
    assert any("model" in m for m in _messages(harness="opencode", model=""))


def test_opencode_on_subscription_with_claude_agent_model_is_clean():
    assert (
        _messages(
            harness="opencode", model="claude-agent/sonnet", provider="subscription"
        )
        == []
    )


@pytest.mark.parametrize("model", ["opus", "deepseek/x", "claude-agent"])
def test_subscription_model_without_claude_agent_prefix_is_reported(model):
    messages = _messages(harness="opencode", model=model, provider="subscription")
    assert len(messages) == 1
    assert "claude-agent" in messages[0] and model in messages[0]


def test_deepseek_with_claude_agent_model_is_reported():
    messages = _messages(harness="opencode", model="claude-agent/x")
    assert len(messages) == 1 and "deepseek" in messages[0]


def test_deepseek_with_deepseek_model_is_clean():
    assert _messages(harness="opencode", model="deepseek/x") == []


def test_opencode_provider_of_maps_the_id_table():
    assert provider_policy.opencode_provider_of("subscription") == "claude-agent"
    assert provider_policy.opencode_provider_of("copilot") == "github-copilot"
    assert provider_policy.opencode_provider_of("free") == "opencode"
    assert provider_policy.opencode_provider_of("deepseek") == "deepseek"
    assert provider_policy.opencode_provider_of("local") == "local"


def test_model_prefix_must_match_provider():
    messages = _messages(harness="opencode", model="copilot/gpt")
    assert len(messages) == 1
    assert "copilot" in messages[0] and "deepseek" in messages[0]


def test_model_without_a_slash_is_reported():
    assert any("provider" in m for m in _messages(harness="opencode", model="x"))


# --[ an agent's own provider list ]--------------------------------------------


def test_opencode_agent_with_a_provider_list_needs_no_model():
    assert _messages(harness="opencode", providers=["deepseek", "free"]) == []


def test_a_provider_list_may_reorder_the_orgs():
    assert _messages(harness="opencode", providers=["subscription", "deepseek"]) == []


def test_a_provider_outside_the_orgs_list_is_reported():
    roster = _roster(harness="opencode", providers=["deepseek", "free"])
    roster["org_providers"]["alpha"] = ["deepseek"]
    found = provider_policy.agent_problems(roster, "dev@alpha", ORGS)
    messages = [problem.message for problem in found]
    assert len(messages) == 1 and "free" in messages[0]


def test_an_empty_provider_list_is_reported():
    messages = _messages(harness="opencode", providers=[])
    assert len(messages) == 1 and "non-empty" in messages[0]


def test_a_repeated_provider_is_reported():
    messages = _messages(harness="opencode", providers=["deepseek", "deepseek"])
    assert len(messages) == 1 and "deepseek" in messages[0]


def test_an_unknown_provider_id_is_reported():
    messages = _messages(harness="opencode", providers=["deepseek", "aider"])
    assert len(messages) == 1 and "aider" in messages[0]


def test_a_provider_list_with_a_model_still_checks_the_prefix():
    messages = _messages(
        harness="opencode", providers=["deepseek"], model="copilot/gpt"
    )
    assert len(messages) == 1 and "deepseek" in messages[0]
