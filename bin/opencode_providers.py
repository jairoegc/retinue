# ----------------------------------------------------------------------------
#  FILE     opencode_providers.py
#  PURPOSE  Build OpenCode's provider blocks (with prices) from the roster.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  WHY      oc_serve and delegate must hand OpenCode the same blocks, or the
#           cost a run reports differs from the cost the ledger trusts.
#  READ     Prices are USD per million tokens, the unit OpenCode's `cost`
#           uses. The price table wins over a `cost` typed into a block.
# ----------------------------------------------------------------------------
"""Provider blocks and model prices from the instance roster."""

import copy

from headless_opencode import CLAUDE_AGENT_PROVIDER, default_provider_block
from provider_policy import opencode_provider_of

# Price keys OpenCode understands in a model's `cost`.
COST_KEYS = ("input", "output", "cache_read")

# --[ 1. blocks ]--------------------------------------------------------------
#
# Owns the roster -> OpenCode provider mapping. Callers get fresh copies and
# may mutate them.


def _providers(roster: dict) -> dict:
    found = roster.get("providers") or {}
    return {k: v for k, v in found.items() if isinstance(v, dict)}


def _apply_prices(block: dict, prices: dict) -> None:
    models = block.setdefault("models", {})
    for model, price in (prices.get("models") or {}).items():
        entry = models.setdefault(model, {"name": model})
        cost = {k: price[k] for k in COST_KEYS if k in price}
        if cost:
            entry["cost"] = cost


def provider_blocks(roster: dict) -> dict:
    """Build the OpenCode `provider` mapping for a roster.

    Args:
        roster: the instance roster; reads providers.<id>.opencode and
            providers.<id>.prices.

    Returns:
        OpenCode provider id -> block. Roster blocks win over the default
        for the same id; prices are written into each model's `cost`.
    """
    blocks = dict(copy.deepcopy(default_provider_block(CLAUDE_AGENT_PROVIDER)))
    providers = _providers(roster)
    for roster_id, record in providers.items():
        if record.get("opencode"):
            blocks[opencode_provider_of(roster_id)] = copy.deepcopy(record["opencode"])
    for roster_id, record in providers.items():
        prices = record.get("prices")
        if prices and prices.get("models"):
            key = opencode_provider_of(roster_id)
            _apply_prices(blocks.setdefault(key, {}), prices)
    return blocks


# --[ 2. prices ]--------------------------------------------------------------


def price_of(roster: dict, roster_provider: str, model: str) -> dict | None:
    """Return the price entry for a model, or None when it is unpriced.

    Args:
        roster: the instance roster.
        roster_provider: roster provider id, e.g. `deepseek`.
        model: `<provider>/<id>` or a bare `<id>`.

    Returns:
        The entry with at least input and output, else None. An unpriced
        model is never free.
    """
    record = _providers(roster).get(roster_provider, {})
    models = (record.get("prices") or {}).get("models") or {}
    bare = model.split("/", 1)[1] if "/" in model else model
    price = models.get(bare)
    if not isinstance(price, dict) or "input" not in price or "output" not in price:
        return None
    return price
