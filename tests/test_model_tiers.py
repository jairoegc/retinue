# ----------------------------------------------------------------------------
#  FILE     test_model_tiers.py
#  PURPOSE  Prove the tier walk: explicit wins, order holds, refusals name.
#  PART OF  retinue
#  CREATED  2026-11-14
# ----------------------------------------------------------------------------
#  READ     No files, no instance, no ledger: the resolver is pure, so every
#           case is a roster dict here.
# ----------------------------------------------------------------------------

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import model_tiers


def provider(models: dict) -> dict:
    return {"models": models}


ROSTER = {
    "org_providers": {
        # free first on purpose: it has no smart model (design D4).
        "personal": ["free", "deepseek", "subscription"],
        "corp": ["subscription", "copilot"],
        "thin": ["free"],
    },
    "providers": {
        "free": provider({
            "standard": ["free-a", "free-b"],
            "fast": ["free-fast"],
        }),
        "deepseek": provider({
            "smart": ["ds-pro"],
            "standard": ["ds-flash"],
            "fast": ["ds-flash"],
        }),
        "copilot": provider({
            "smart": ["gpt-s"],
            "standard": ["gpt-std"],
            "fast": ["gpt-fast"],
        }),
        "subscription": provider({
            "smart": ["opus"],
            "standard": ["sonnet"],
            "fast": ["haiku"],
        }),
    },
}  # fmt: skip


# --[ tiers present ]----------------------------------------------------------


def test_a_roster_naming_no_models_has_no_tiers():
    assert model_tiers.has_tiers({"providers": {"deepseek": {}}}) is False
    assert model_tiers.has_tiers({"providers": {}}) is False
    assert model_tiers.has_tiers({}) is False


def test_one_provider_with_one_tier_is_enough_to_have_tiers():
    assert model_tiers.has_tiers({"providers": {"x": provider({"fast": ["m"]})}})


def test_a_malformed_models_block_is_not_tiers():
    assert model_tiers.has_tiers({"providers": {"x": {"models": "fast"}}}) is False
    assert model_tiers.tier_models({"providers": {"x": {"models": "fast"}}}, "x",
                                   "fast") == ()  # fmt: skip


# --[ explicit ]---------------------------------------------------------------


def test_an_explicit_model_wins_over_the_walk():
    chosen = model_tiers.resolve_model(
        ROSTER, "personal", "standard", explicit="claude-agent/opus"
    )
    assert chosen.ok
    assert (chosen.provider, chosen.model) == ("subscription", "opus")
    assert chosen.tier == "standard"


def test_an_explicit_model_outside_the_org_is_refused_naming_both():
    chosen = model_tiers.resolve_model(
        ROSTER, "corp", "smart", explicit="deepseek/ds-pro"
    )
    assert not chosen.ok
    assert "deepseek" in chosen.reason and "corp" in chosen.reason


def test_a_bare_explicit_model_belongs_to_the_subscription():
    # Claude Code's aliases (`--model opus`) only ever name a subscription
    # model, so a bare id is the subscription's own.
    chosen = model_tiers.resolve_model(ROSTER, "personal", "fast", explicit="haiku")
    assert (chosen.provider, chosen.model) == ("subscription", "haiku")


def test_a_bare_explicit_model_is_refused_where_the_org_lists_no_subscription():
    roster = {"org_providers": {"bare": ["free"]}, "providers": ROSTER["providers"]}
    chosen = model_tiers.resolve_model(roster, "bare", "fast", explicit="haiku")
    assert not chosen.ok and "subscription" in chosen.reason and "bare" in chosen.reason


# --[ the walk ]---------------------------------------------------------------


def test_the_walk_order_across_providers_is_the_org_order():
    chosen = model_tiers.resolve_model(ROSTER, "personal", "smart")
    # free has no smart model: the walk moves on, in the org's own order.
    assert (chosen.provider, chosen.model) == ("deepseek", "ds-pro")


def test_the_first_provider_in_the_order_wins():
    chosen = model_tiers.resolve_model(ROSTER, "corp", "standard")
    assert (chosen.provider, chosen.model) == ("subscription", "sonnet")


def test_the_first_model_of_a_providers_tier_list_wins():
    chosen = model_tiers.resolve_model(ROSTER, "personal", "standard")
    assert (chosen.provider, chosen.model) == ("free", "free-a")


def test_a_provider_with_no_list_for_the_tier_is_skipped():
    chosen = model_tiers.resolve_model(ROSTER, "personal", "fast")
    assert (chosen.provider, chosen.model) == ("free", "free-fast")


def test_only_the_reachable_providers_are_walked():
    chosen = model_tiers.resolve_model(
        ROSTER, "personal", "standard", providers=("subscription",)
    )
    assert (chosen.provider, chosen.model) == ("subscription", "sonnet")


def test_reachable_providers_are_walked_in_the_callers_order():
    chosen = model_tiers.resolve_model(
        ROSTER, "personal", "standard", providers=("subscription", "deepseek")
    )
    assert chosen.provider == "subscription"
    chosen = model_tiers.resolve_model(
        ROSTER, "personal", "standard", providers=("deepseek", "subscription")
    )
    assert chosen.provider == "deepseek"


# --[ refusals ]---------------------------------------------------------------


def test_nothing_resolves_refuses_naming_the_tier_and_the_org():
    chosen = model_tiers.resolve_model(ROSTER, "thin", "smart")
    assert not chosen.ok
    assert chosen.provider is None and chosen.model is None
    assert "smart" in chosen.reason
    assert "thin" in chosen.reason
    assert "free" in chosen.reason


def test_an_unknown_tier_is_refused_naming_the_three():
    chosen = model_tiers.resolve_model(ROSTER, "personal", "huge")
    assert not chosen.ok
    assert "smart" in chosen.reason and "fast" in chosen.reason


def test_an_org_with_no_provider_list_is_refused_naming_the_org():
    chosen = model_tiers.resolve_model(ROSTER, "nowhere", "standard")
    assert not chosen.ok and "nowhere" in chosen.reason


def test_a_reachability_filter_that_empties_the_walk_is_refused():
    chosen = model_tiers.resolve_model(
        ROSTER, "personal", "standard", providers=("copilot",)
    )
    assert not chosen.ok
    assert "copilot" in chosen.reason or "personal" in chosen.reason


# --[ the budget hook ]--------------------------------------------------------


def test_a_refused_candidate_is_skipped_to_the_next_provider():
    def passes(candidate):
        if candidate.provider == "deepseek":
            return "deepseek reached its monthly limit"
        return None

    chosen = model_tiers.resolve_model(ROSTER, "personal", "smart", passes=passes)
    assert (chosen.provider, chosen.model) == ("subscription", "opus")


def test_a_refusal_reason_carries_into_the_walk_refusal():
    chosen = model_tiers.resolve_model(
        ROSTER, "thin", "fast", passes=lambda candidate: "free is exhausted"
    )
    assert not chosen.ok and "free is exhausted" in chosen.reason


# --[ candidates ]-------------------------------------------------------------


def test_candidates_yields_the_walk_in_order():
    found = [
        (c.provider, c.model)
        for c in model_tiers.candidates(ROSTER, "personal", "standard")
    ]
    assert found == [("free", "free-a"), ("free", "free-b"), ("deepseek", "ds-flash"),
                     ("subscription", "sonnet")]  # fmt: skip


def test_candidates_honours_the_reachable_filter_and_an_unknown_tier():
    assert list(model_tiers.candidates(ROSTER, "personal", "huge")) == []
    assert [c.provider for c in model_tiers.candidates(
        ROSTER, "corp", "fast", providers=("copilot",))] == ["copilot"]  # fmt: skip


# --[ what a caller prints and runs ]------------------------------------------


def test_the_label_names_provider_tier_and_model():
    chosen = model_tiers.resolve_model(ROSTER, "corp", "fast")
    assert chosen.label() == "subscription/fast/haiku"


def test_the_full_model_carries_the_opencode_provider_id():
    chosen = model_tiers.resolve_model(ROSTER, "personal", "smart")
    assert chosen.full_model == "deepseek/ds-pro"


def test_a_budget_hook_adapter_translates_provider_and_model():
    seen = []

    def check(provider, model):
        seen.append((provider, model))

    chosen = model_tiers.resolve_model(
        ROSTER, "personal", "standard", passes=model_tiers.budget_passes(check)
    )
    assert chosen.provider == "free"
    assert seen == [("free", "opencode/free-a")]
