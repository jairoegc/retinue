# ----------------------------------------------------------------------------
#  FILE     model_tiers.py
#  PURPOSE  Turn a task's tier into the provider and model that will run it.
#  PART OF  retinue
#  CREATED  2026-11-14
# ----------------------------------------------------------------------------
#  WHY      The provider list says who may run a task; nothing said how much
#           model it needs. A tier (`smart`, `standard`, `fast`) describes the
#           work, and each provider maps it to its own models in the roster.
#  READ     Pure: no I/O, no ledger, no instance. Roster, org, tier and an
#           optional explicit model come in as arguments.
#  READ     One walk decides everything: the org's provider order, then each
#           provider's tier list. A provider with no list for the tier is
#           skipped, never guessed at. The model ids are the provider's own,
#           as written in `providers.<id>.models.<tier>`.
#  READ     An explicit model without a provider prefix is a Claude Code
#           alias (`--model opus`), so it belongs to the subscription; one
#           with a prefix (`deepseek/deepseek-flash`) is checked against the
#           org's list.
#  GOTCHA   Budget is the caller's job. `passes` is the hook: a metered
#           provider at its month limit is skipped inside this same walk, so
#           the order is never re-implemented outside this file.
# ----------------------------------------------------------------------------
"""Resolve a task tier to a provider and model from the roster."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from provider_policy import (
    SUBSCRIPTION,
    opencode_provider_of,
    org_providers,
    roster_provider_of,
)

TIERS = ("smart", "standard", "fast")
DEFAULT_TIER = "standard"


@dataclass(frozen=True)
class Resolution:
    """The provider, tier and model one task would run on.

    Attributes:
        provider: Roster provider id, or None when nothing resolved.
        tier: The tier that was asked for.
        model: The provider's own model id, or None when nothing resolved.
        reason: Why the resolution was refused; empty when it succeeded.
    """

    provider: str | None
    tier: str
    model: str | None
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.reason == ""

    @property
    def full_model(self) -> str:
        """The model as OpenCode names it: `<opencode provider>/<model>`."""
        return f"{opencode_provider_of(self.provider)}/{self.model}"

    def label(self) -> str:
        """What a caller prints: `provider/tier/model`."""
        return f"{self.provider}/{self.tier}/{self.model}"


# --[ 1. the roster's records ]------------------------------------------------
#
# Owns reading `providers.<id>.models`. A missing or mistyped key means the
# provider serves no tier; it is never an exception, because a roster with no
# tiers must keep working exactly as before.


def provider_index(roster: dict) -> dict:
    """Return the roster's provider records, keeping only the objects."""
    found = roster.get("providers") if isinstance(roster, dict) else None
    if not isinstance(found, dict):
        return {}
    return {name: record for name, record in found.items() if isinstance(record, dict)}


def tier_models(roster: dict, provider: str, tier: str) -> tuple[str, ...]:
    """Return one provider's ordered models for a tier, empty when it has none."""
    models = provider_index(roster).get(provider, {}).get("models")
    if not isinstance(models, dict):
        return ()
    listed = models.get(tier)
    if not isinstance(listed, list):
        return ()
    return tuple(model for model in listed if isinstance(model, str) and model)


def has_tiers(roster: dict) -> bool:
    """True when any provider names a model for any tier.

    A roster without tiers predates the change: callers then keep using the
    agent's own provider and model.
    """
    return any(
        tier_models(roster, provider, tier)
        for provider in provider_index(roster)
        for tier in TIERS
    )


def tier_of(agent: dict, tier: str | None = None) -> str:
    """Return the tier to use: the one asked for, the agent's, else standard."""
    return tier or (agent or {}).get("tier") or DEFAULT_TIER


# --[ 2. the walk ]------------------------------------------------------------
#
# Owns who may serve a tier. `providers` is the order the caller can reach:
# None leaves the org's order to decide; a tuple is walked in its own order,
# filtered to the org's list. An agent's ordered `providers` therefore keeps
# its order inside what the org approved.


def _walked(roster: dict, org: str | None, providers: Iterable[str] | None) -> list:
    listed = org_providers(roster, org) or []
    if providers is None:
        return list(listed)
    allowed = set(listed)
    return [provider for provider in providers if provider in allowed]


def _refused(tier: str, reason: str) -> Resolution:
    return Resolution(None, tier, None, reason)


def _walk(roster: dict, org: str | None, tier: str, providers) -> Iterator[tuple]:
    for provider in _walked(roster, org, providers):
        yield provider, tier_models(roster, provider, tier)


def candidates(
    roster: dict,
    org: str | None,
    tier: str,
    providers: Iterable[str] | None = None,
) -> Iterator[Resolution]:
    """Yield every (provider, model) that serves a tier, in walk order.

    A caller that has its own veto (a monthly budget) asks this and takes
    the first candidate it accepts. Nothing is filtered for it here.

    Args:
        roster: the parsed roster.
        org: the org whose provider order decides.
        tier: `smart`, `standard` or `fast`.
        providers: the providers the caller's harness can reach, or None for
            the whole org list.
    """
    if tier not in TIERS:
        return
    for provider, models in _walk(roster, org, tier, providers):
        for model in models:
            yield Resolution(provider, tier, model)


def _explicit(roster: dict, org: str | None, tier: str, explicit: str, providers):
    prefix, separator, name = explicit.partition("/")
    provider = roster_provider_of(prefix) if separator else SUBSCRIPTION
    model = name if separator else explicit
    listed = org_providers(roster, org) or []
    if provider not in listed:
        return _refused(
            tier,
            f"model {explicit} runs on {provider}, which is not in org {org}'s "
            f"provider list ({', '.join(listed) or 'empty'}).",
        )
    if providers is not None and provider not in set(providers):
        return _refused(
            tier,
            f"model {explicit} runs on {provider}, which this harness cannot "
            f"reach; it reaches {', '.join(providers)}.",
        )
    return Resolution(provider, tier, model)


def resolve_model(
    roster: dict,
    org: str | None,
    tier: str,
    explicit: str | None = None,
    providers: Iterable[str] | None = None,
    passes: Callable[[Resolution], str | None] | None = None,
) -> Resolution:
    """Choose the provider and model one task runs on.

    An explicit model wins outright, if its provider is in the org's list.
    Otherwise the org's provider order is walked, then each provider's own
    order for the tier, and the first model that passes `passes` is taken.

    Args:
        roster: the parsed roster.
        org: the org whose provider order decides.
        tier: `smart`, `standard` or `fast`.
        explicit: a model the operator named; never a tier decision.
        providers: the providers the caller's harness can reach, or None.
        passes: a veto per candidate, e.g. a monthly budget; it returns None
            to accept, or the reason it refuses.

    Returns:
        The chosen Resolution, or a refused one carrying `reason`, never a
        provider outside the org's list.
    """
    if tier not in TIERS:
        return _refused(tier, f"unknown tier {tier!r}; tiers are {', '.join(TIERS)}.")
    listed = org_providers(roster, org)
    if not listed:
        return _refused(tier, f"org {org} has no provider list.")
    if explicit:
        return _explicit(roster, org, tier, explicit, providers)

    walked = _walked(roster, org, providers)
    tried = []
    for provider, models in _walk(roster, org, tier, providers):
        if not models:
            tried.append(f"{provider} lists no {tier} model")
            continue
        for model in models:
            candidate = Resolution(provider, tier, model)
            reason = passes(candidate) if passes else None
            if reason:
                tried.append(reason)
                continue
            return candidate
    if not walked:
        return _refused(
            tier,
            f"no provider of org {org} can serve {tier}: the org lists "
            f"{', '.join(listed)}, none reachable here.",
        )
    return _refused(
        tier,
        f"no {tier} model for org {org}: "
        f"{'; '.join(tried) or 'every provider lists none'}.",
    )


# --[ 3. the budget adapter ]--------------------------------------------------
#
# Owns the one conversion between a candidate and a caller's budget check, so
# delegate and spawn never hand-build the model string that check needs.


def budget_passes(
    check: Callable[[str, str], str | None],
) -> Callable[[Resolution], str | None]:
    """Adapt `check(provider, model) -> reason|None` to the resolver's hook."""

    def passes(candidate: Resolution) -> str | None:
        return check(candidate.provider, candidate.full_model)

    return passes
