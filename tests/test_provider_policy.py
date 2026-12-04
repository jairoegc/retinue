# Provider policy rules (design D1-D4) as specifications. One mutation per
# test on a roster that is clean, so each test names the rule it breaks.

import copy
import json
from pathlib import Path

import instance
import provider_policy
import pytest
from provider_policy import ProviderPolicyError

ENGINE = Path(__file__).resolve().parent.parent
EXAMPLE = ENGINE / "instance.example"
ORGS = ("alpha", "beta")

PERSONAL_ORDER = ["free", "deepseek", "codex", "copilot", "subscription"]
CORPORATE_ORDER = ["subscription", "copilot", "free"]

GOOD_ROSTER = {
    "org_providers": {"alpha": PERSONAL_ORDER, "beta": CORPORATE_ORDER},
    "providers": {
        "copilot": {"budget": {"monthly_credits": 100}},
        "deepseek": {"prices": {"as_of": "2026-11-11"}},
    },
    "agents": {
        "chief@alpha": {"org": "alpha", "phone": True, "provider": "subscription"},
        "swarm@alpha": {"org": "alpha", "phone": False, "provider": "deepseek"},
        "dev@alpha": {"org": "alpha", "phone": False},
        "op@beta": {
            "org": "beta",
            "provider": "copilot",
            "harness": "opencode",
            "model": "github-copilot/gpt-4.1",
        },
    },
}


@pytest.fixture
def roster() -> dict:
    return copy.deepcopy(GOOD_ROSTER)


def problems_for(roster: dict) -> list:
    return provider_policy.roster_problems(roster, ORGS)


def only(problems: list):
    assert len(problems) == 1, problems
    return problems[0]


def at(problems: list, where: str):
    found = [p for p in problems if p.where == where]
    assert found, problems
    return found[0]


def test_clean_roster_has_no_problems(roster):
    assert problems_for(roster) == []


def test_roster_without_providers_is_clean():
    roster = {
        "agents": {},
        "org_providers": copy.deepcopy(GOOD_ROSTER["org_providers"]),
    }
    assert provider_policy.roster_problems(roster, ORGS) == []


# --[ the org lists ]---------------------------------------------------------


def test_org_without_a_list_is_reported(roster):
    del roster["org_providers"]["beta"]
    problem = at(problems_for(roster), "org_providers.beta")
    assert "beta" in problem.message
    assert "no provider list" in problem.message


def test_list_for_an_org_not_in_the_instance_is_reported(roster):
    roster["org_providers"]["gamma"] = ["free"]
    problem = only(problems_for(roster))
    assert problem.where == "org_providers.gamma"
    assert "not in the instance" in problem.message


@pytest.mark.parametrize("value", [None, [], "", "free", 3])
def test_malformed_list_is_reported(roster, value):
    roster["org_providers"]["beta"] = value
    problem = at(problems_for(roster), "org_providers.beta")
    assert "list" in problem.message


def test_unknown_provider_in_a_list_names_both_ids(roster):
    roster["org_providers"]["alpha"].append("ollama")
    problem = only(problems_for(roster))
    assert problem.where == "org_providers.alpha"
    assert "ollama" in problem.message
    assert "OpenCode" in problem.message


def test_a_list_naming_local_is_clean(roster):
    roster["org_providers"]["alpha"].insert(0, "local")
    assert not [p for p in problems_for(roster) if p.where == "org_providers.alpha"]


def test_the_default_order_starts_with_the_local_model():
    assert provider_policy.DEFAULT_ORG_PROVIDERS[0] == "local"


def test_repeated_provider_in_a_list_is_reported(roster):
    roster["org_providers"]["alpha"].append("deepseek")
    problem = only(problems_for(roster))
    assert problem.where == "org_providers.alpha"
    assert "once" in problem.message


def test_org_providers_as_a_string_is_reported(roster):
    roster["org_providers"] = "free"
    assert at(problems_for(roster), "org_providers").fix


# --[ one agent ]-------------------------------------------------------------


def test_agent_on_a_provider_outside_its_org_list_is_reported(roster):
    roster["agents"]["swarm@alpha"]["org"] = "beta"
    problem = only(problems_for(roster))
    assert problem.where == "agent swarm@alpha"
    assert "beta" in problem.message
    assert "deepseek" in problem.message


def test_agent_on_an_unmappable_provider_is_reported(roster):
    roster["agents"]["swarm@alpha"]["provider"] = "gemini"
    problem = only(problems_for(roster))
    assert problem.where == "agent swarm@alpha"
    assert "gemini" in problem.message
    assert "OpenCode" in problem.message


def test_agent_without_an_org_is_reported_off_the_subscription(roster):
    del roster["agents"]["swarm@alpha"]["org"]
    problem = only(problems_for(roster))
    assert problem.where == "agent swarm@alpha"
    assert "org" in problem.message


def test_agent_without_an_org_on_the_subscription_is_allowed(roster):
    del roster["agents"]["dev@alpha"]["org"]
    assert problems_for(roster) == []


def test_agent_naming_an_org_not_in_the_instance_is_reported(roster):
    roster["agents"]["swarm@alpha"]["org"] = "gamma"
    problem = only(problems_for(roster))
    assert problem.where == "agent swarm@alpha"
    assert "gamma" in problem.message


def test_subscription_must_appear_in_the_org_list(roster):
    roster["org_providers"]["alpha"].remove("subscription")
    problem = at(problems_for(roster), "agent chief@alpha")
    assert "subscription" in problem.message


def test_phone_reachable_agent_is_not_a_provider_rule(roster):
    roster["agents"]["chief@alpha"]["provider"] = "deepseek"
    assert problems_for(roster) == []


def test_data_classes_are_not_a_provider_rule(roster):
    roster["agents"]["swarm@alpha"]["data_classes"] = ["client", "bogus"]
    assert problems_for(roster) == []


def test_every_problem_carries_a_fix(roster):
    roster["agents"]["swarm@alpha"]["provider"] = "gemini"
    assert only(problems_for(roster)).fix


# --[ agent scoping ]--------------------------------------------------------


def test_agent_problems_ignore_other_agents(roster):
    roster["agents"]["chief@alpha"]["provider"] = "ollama"
    assert provider_policy.agent_problems(roster, "swarm@alpha", ORGS) == []
    assert provider_policy.agent_problems(roster, "chief@alpha", ORGS)


def test_agent_problems_include_its_own_org_list_problems(roster):
    roster["org_providers"]["alpha"].append("ollama")
    problem = only(provider_policy.agent_problems(roster, "swarm@alpha", ORGS))
    assert problem.where == "org_providers.alpha"


def test_agent_problems_ignore_other_orgs_lists(roster):
    roster["org_providers"]["beta"].append("ollama")
    assert provider_policy.agent_problems(roster, "swarm@alpha", ORGS) == []
    assert problems_for(roster)


def test_unknown_agent_is_one_problem(roster):
    problem = only(provider_policy.agent_problems(roster, "ghost@alpha", ORGS))
    assert "ghost@alpha" in problem.message


# --[ refusal ]---------------------------------------------------------------


def test_refuse_raises_with_message_and_fix(roster):
    roster["agents"]["chief@alpha"]["provider"] = "deepseek"
    roster["org_providers"]["alpha"].remove("deepseek")
    expected = provider_policy.agent_problems(roster, "chief@alpha", ORGS)[0]
    with pytest.raises(ProviderPolicyError) as raised:
        provider_policy.refuse_if_violating(roster, "chief@alpha", ORGS)
    assert expected.message in str(raised.value)
    assert expected.fix in str(raised.value)


def test_refuse_does_nothing_for_a_good_agent(roster):
    assert provider_policy.refuse_if_violating(roster, "swarm@alpha", ORGS) is None


def test_refuse_does_not_touch_other_agents(roster):
    roster["agents"]["chief@alpha"]["provider"] = "ollama"
    provider_policy.refuse_if_violating(roster, "swarm@alpha", ORGS)


# --[ malformed input never raises ]-------------------------------------------


def test_providers_as_a_list_is_a_problem(roster):
    roster["providers"] = []
    assert problems_for(roster)


def test_agent_as_a_string_is_a_problem(roster):
    roster["agents"]["dev@alpha"] = "oops"
    assert only(problems_for(roster)).where == "agent dev@alpha"


@pytest.mark.parametrize("junk", [None, [], "x", 3, {"agents": 3}, {"providers": 3}])
def test_junk_roster_never_raises(junk):
    provider_policy.roster_problems(junk, ORGS)
    provider_policy.agent_problems(junk, "a@b", ORGS)


def test_unhashable_list_entry_is_a_problem_not_a_crash(roster):
    roster["org_providers"]["alpha"].append({"provider": "free"})
    assert any(p.where == "org_providers.alpha" for p in problems_for(roster))


# --[ the id table, the example instance, the loaders ]------------------------


def test_id_table_maps_both_ways():
    assert provider_policy.opencode_provider_of("subscription") == "claude-agent"
    assert provider_policy.opencode_provider_of("copilot") == "github-copilot"
    assert provider_policy.opencode_provider_of("free") == "opencode"
    assert provider_policy.opencode_provider_of("deepseek") == "deepseek"
    assert provider_policy.opencode_provider_of("codex") == "codex"
    assert provider_policy.opencode_provider_of("local") == "local"
    assert provider_policy.roster_provider_of("local") == "local"
    assert provider_policy.roster_provider_of("github-copilot") == "copilot"
    assert provider_policy.roster_provider_of("opencode") == "free"


def test_example_instance_roster_has_no_problems():
    loaded = instance.load(EXAMPLE)
    assert provider_policy.roster_problems(loaded.roster, loaded.data["orgs"]) == []


def test_loader_and_gate_load_a_roster_that_breaks_every_rule(tmp_path, monkeypatch):
    for source in EXAMPLE.rglob("*"):
        target = tmp_path / "inst" / source.relative_to(EXAMPLE)
        if source.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
    home = tmp_path / "inst"
    path = home / "roster.json"
    roster = json.loads(path.read_text())
    roster["org_providers"] = {"nowhere": ["local", "local"], "personal": []}
    roster["providers"] = []
    roster["agents"]["planner@acme"]["provider"] = "gemini"
    path.write_text(json.dumps(roster))

    loaded = instance.load(home)
    assert provider_policy.roster_problems(loaded.roster, loaded.data["orgs"])
    assert instance.read_roster(path)["agents"]

    # The gate reads its policy, written from this roster: generation must
    # not refuse a roster the provider rules reject.
    import gate_policy

    assert gate_policy.generate(home)["agents"]
