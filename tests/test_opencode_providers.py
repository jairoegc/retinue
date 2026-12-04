# provider_blocks / price_of: pure functions over a synthetic roster.

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
from headless_opencode import default_provider_block
from opencode_providers import price_of, provider_blocks

BLOCK = {"npm": "@ai-sdk/openai-compatible", "models": {"chat": {"name": "chat"}}}


def roster_with(**providers) -> dict:
    return {"providers": providers}


def test_default_block_is_always_present():
    assert provider_blocks({}) == default_provider_block("claude-agent")


def test_roster_block_is_keyed_by_opencode_id():
    blocks = provider_blocks(roster_with(deepseek={"opencode": BLOCK}))
    assert blocks["deepseek"] == BLOCK
    assert "claude-agent" in blocks


def test_roster_block_beats_default_for_the_same_key():
    mine = {"models": {"x": {}}}
    blocks = provider_blocks(roster_with(subscription={"opencode": mine}))
    assert blocks["claude-agent"] == mine


def test_blocks_are_copies_not_the_roster_objects():
    roster = roster_with(deepseek={"opencode": BLOCK})
    provider_blocks(roster)["deepseek"]["models"]["chat"]["x"] = 1
    assert "x" not in BLOCK["models"]["chat"]


def test_prices_become_cost_on_an_existing_model():
    prices = {"models": {"chat": {"input": 2, "output": 4, "cache_read": 0.5}}}
    roster = roster_with(deepseek={"opencode": BLOCK, "prices": prices})
    cost = provider_blocks(roster)["deepseek"]["models"]["chat"]["cost"]
    assert cost == {"input": 2, "output": 4, "cache_read": 0.5}


def test_only_present_price_keys_are_written():
    prices = {"models": {"chat": {"input": 2, "output": 4}}}
    roster = roster_with(deepseek={"opencode": BLOCK, "prices": prices})
    assert provider_blocks(roster)["deepseek"]["models"]["chat"]["cost"] == {
        "input": 2,
        "output": 4,
    }


def test_unlisted_model_is_added_with_its_name():
    prices = {"models": {"pro": {"input": 1, "output": 3}}}
    roster = roster_with(deepseek={"opencode": BLOCK, "prices": prices})
    models = provider_blocks(roster)["deepseek"]["models"]
    assert models["pro"] == {"name": "pro", "cost": {"input": 1, "output": 3}}
    assert "chat" in models


def test_price_table_beats_a_cost_already_in_the_block():
    block = {"models": {"chat": {"cost": {"input": 99, "output": 99}}}}
    prices = {"models": {"chat": {"input": 2, "output": 4}}}
    roster = roster_with(deepseek={"opencode": block, "prices": prices})
    cost = provider_blocks(roster)["deepseek"]["models"]["chat"]["cost"]
    assert cost == {"input": 2, "output": 4}


def test_no_prices_means_no_cost_key():
    blocks = provider_blocks(roster_with(deepseek={"opencode": BLOCK}))
    assert "cost" not in blocks["deepseek"]["models"]["chat"]


def test_prices_without_an_opencode_block_still_create_the_provider():
    prices = {"models": {"pro": {"input": 1, "output": 3}}}
    blocks = provider_blocks(roster_with(deepseek={"prices": prices}))
    assert blocks["deepseek"]["models"]["pro"]["cost"] == {"input": 1, "output": 3}


PRICED = roster_with(
    deepseek={"prices": {"models": {"chat": {"input": 2, "output": 4}}}},
    partial={"prices": {"models": {"half": {"input": 2}}}},
)


def test_price_of_accepts_provider_prefixed_model():
    assert price_of(PRICED, "deepseek", "deepseek/chat") == {"input": 2, "output": 4}


def test_price_of_accepts_bare_model():
    assert price_of(PRICED, "deepseek", "chat") == {"input": 2, "output": 4}


def test_price_of_unlisted_model_is_none():
    assert price_of(PRICED, "deepseek", "deepseek/other") is None


def test_price_of_missing_output_is_none():
    assert price_of(PRICED, "partial", "half") is None


def test_price_of_unknown_provider_is_none():
    assert price_of(PRICED, "nobody", "chat") is None


def test_price_of_subscription_is_none():
    assert price_of(PRICED, "subscription", "claude-agent/haiku") is None
