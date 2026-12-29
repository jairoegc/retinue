# ----------------------------------------------------------------------------
#  FILE     provider_policy.py
#  PURPOSE  Check the roster's provider lists and say what is wrong.
#  PART OF  retinue
#  CREATED  2026-11-10
# ----------------------------------------------------------------------------
#  WHY      Which providers an org may use is one ordered list in the roster,
#           and a wrong record must be found by doctor and refuse only the
#           one agent it belongs to, never the loader or the gate.
#  READ     Pure on purpose: no I/O, no other engine script. The roster and
#           the org names come in as arguments; the MCP servers an agent's
#           folder declares come in as a callback, none when not given.
#  READ     One table owns the ids: roster `copilot` is OpenCode
#           `github-copilot`, roster `free` is OpenCode `opencode`, roster
#           `local` is OpenCode `local`. A provider
#           missing from it is refused, and doctor names it.
#  GOTCHA   Never raises on a malformed roster: a missing or mistyped key is
#           itself a Problem. Only refuse_if_violating raises.
# ----------------------------------------------------------------------------
"""Provider policy rules over a roster dict (see the provider-routing spec)."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import oc_permissions

SUBSCRIPTION = "subscription"  # the Claude subscription's id in the roster

# Roster provider id -> OpenCode provider id. The reverse map is built from
# this, never typed twice.
OPENCODE_PROVIDER_IDS = {
    SUBSCRIPTION: "claude-agent",
    "copilot": "github-copilot",
    "free": "opencode",
    "deepseek": "deepseek",
    "codex": "codex",
    "local": "local",  # the model server on the operator's machine (local-model-service)
}
ROSTER_PROVIDER_IDS = {oc: roster for roster, oc in OPENCODE_PROVIDER_IDS.items()}
ROSTER_PROVIDERS = tuple(OPENCODE_PROVIDER_IDS)
# A folder in no org behaves like a personal one, per design D4.
DEFAULT_ORG_PROVIDERS = ("local", "free", "deepseek", "codex", "copilot", SUBSCRIPTION)

PROVIDER_HELP = ", ".join(ROSTER_PROVIDERS)
FIX_AGENT = "edit agents.{agent} in the instance roster.json"
FIX_ORG_LIST = "edit org_providers.{org} in the instance roster.json"


@dataclass(frozen=True)
class Problem:
    """One thing wrong in the roster.

    Attributes:
        where: Roster location, e.g. "org_providers.acme" or "agent chief".
        message: One plain sentence naming the agent, provider or org.
        fix: One line saying where to edit.
    """

    where: str
    message: str
    fix: str


class ProviderPolicyError(Exception):
    """An agent's roster record breaks the provider policy."""


# --[ 1. the id table ]--------------------------------------------------------
#
# Owns both directions of roster <-> OpenCode ids. The policy validates
# against the table; the callers below only ask it to translate.


def opencode_provider_of(roster_provider: str) -> str:
    """Return the OpenCode provider id for a roster provider id.

    An id the table does not know is returned unchanged so a custom provider
    block still builds; the policy reports it as unmappable instead.
    """
    return OPENCODE_PROVIDER_IDS.get(roster_provider, roster_provider)


def roster_provider_of(opencode_provider_id: str) -> str:
    """Return the roster provider id for an OpenCode provider id."""
    return ROSTER_PROVIDER_IDS.get(opencode_provider_id, opencode_provider_id)


def is_mappable(roster_provider: str) -> bool:
    """Return whether the id table knows this roster provider id."""
    return roster_provider in OPENCODE_PROVIDER_IDS


# --[ 2. the org lists ]-------------------------------------------------------
#
# Owns org_providers: one ordered list per org, both allow-list and
# preference. Absent for an org the instance defines is a problem: doctor
# must name the org rather than let a session guess.


def _org_lists(roster: dict) -> dict:
    lists = roster.get("org_providers", {})
    return lists if isinstance(lists, dict) else {}


def org_providers(roster: dict, org: str | None) -> list[str] | None:
    """Return the ordered providers an org may use.

    Args:
        roster: the parsed roster.
        org: the org, or None when the folder belongs to none.

    Returns:
        The org's list, the default personal list when there is no org, or
        None when the org is known but has no list (the caller refuses).
    """
    if org is None:
        return list(DEFAULT_ORG_PROVIDERS)
    found = _org_lists(roster).get(org)
    return list(found) if isinstance(found, list) else None


def _list_problems(org: str, value: object, orgs: frozenset) -> list[Problem]:
    # One org_providers entry: a known org, a non-empty list of mappable ids,
    # each listed once.
    where = f"org_providers.{org}"
    fix = FIX_ORG_LIST.format(org=org)
    if org not in orgs:
        return [
            Problem(
                where,
                f"Org {org} has a provider list but is not in the instance.",
                f"remove {where} or add {org} to orgs in the instance.json",
            )
        ]
    if not isinstance(value, list) or not value:
        return [
            Problem(
                where,
                f"Org {org}'s provider list is not a non-empty list.",
                fix,
            )
        ]
    found = []
    unknown = [
        p for p in value if not isinstance(p, str) or p not in OPENCODE_PROVIDER_IDS
    ]
    if unknown:
        found.append(
            Problem(
                where,
                f"Org {org}'s provider list names {unknown}, which has no "
                f"OpenCode provider id; known roster ids are {PROVIDER_HELP}.",
                fix,
            )
        )
    known = [p for p in value if isinstance(p, str) and p in OPENCODE_PROVIDER_IDS]
    repeated = sorted({p for p in known if known.count(p) > 1})
    if repeated:
        found.append(
            Problem(
                where,
                f"Org {org}'s provider list lists {repeated} more than once.",
                fix,
            )
        )
    return found


def _all_list_problems(roster: dict, orgs: frozenset) -> list[Problem]:
    if not isinstance(roster.get("org_providers", {}), dict):
        return [
            Problem(
                "org_providers",
                "The roster's 'org_providers' is not an object.",
                "edit org_providers in the instance roster.json",
            )
        ]
    lists = _org_lists(roster)
    found = []
    for org, value in lists.items():
        found.extend(_list_problems(org, value, orgs))
    for org in sorted(orgs):
        if org not in lists:
            found.append(
                Problem(
                    f"org_providers.{org}",
                    f"Org {org} has no provider list.",
                    FIX_ORG_LIST.format(org=org),
                )
            )
    return found


# --[ 3. one agent ]-----------------------------------------------------------
#
# Owns the agent's own record against its org's list. A rule that needs the
# list is skipped when the list is already reported.


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _harness_problems(agent_id: str, agent: dict, provider: str) -> list[Problem]:
    # A record without `harness` runs on OpenCode; `claude` is retired.
    where = f"agent {agent_id}"
    fix = FIX_AGENT.format(agent=agent_id)
    harness = agent.get("harness", "opencode")
    if harness == "claude":
        return [
            Problem(
                where,
                f"Agent {agent_id} names harness 'claude', which is retired; "
                "OpenCode is the only harness.",
                fix,
            )
        ]
    if harness != "opencode":
        return [
            Problem(
                where,
                f"Agent {agent_id} names harness {harness!r}; "
                "the only valid harness is opencode.",
                fix,
            )
        ]
    # With no model and no harness field, the tier tables pick the model.
    if "harness" not in agent and "model" not in agent:
        return []
    if harness != "opencode" or not is_mappable(provider):
        return []
    found = []
    expected = opencode_provider_of(provider)
    model = agent.get("model")
    # An ordered provider list hands the model choice to the tier tables, so
    # the record need not name one. A roster with no tiers is caught when
    # delegate tries to run the agent.
    if not _is_text(model) and "providers" in agent:
        return []
    if not _is_text(model):
        return [
            Problem(
                where,
                f"Agent {agent_id} runs on opencode but has no 'model' "
                "(<provider>/<model>).",
                fix,
            )
        ]
    if not model.startswith(f"{expected}/"):
        found.append(
            Problem(
                where,
                f"Agent {agent_id} has model {model!r} whose provider prefix "
                f"is not {expected}; use {expected}/<model>.",
                fix,
            )
        )
    return found


def _providers_problems(
    agent_id: str, agent: dict, org: object, roster: dict, orgs: frozenset
) -> list[Problem]:
    # An agent may narrow its org's order and set its own, never name a
    # provider the org refused. Shape first: a malformed list is one problem,
    # not one per member.
    if "providers" not in agent:
        return []
    where = f"agent {agent_id}"
    fix = FIX_AGENT.format(agent=agent_id)
    value = agent.get("providers")
    if not isinstance(value, list) or not value:
        return [
            Problem(where, f"Agent {agent_id}'s 'providers' is not a non-empty list.", fix)
        ]  # fmt: skip
    unknown = [
        p for p in value if not isinstance(p, str) or p not in OPENCODE_PROVIDER_IDS
    ]
    if unknown:
        return [
            Problem(
                where,
                f"Agent {agent_id}'s provider list names {unknown}, which has "
                f"no OpenCode provider id; known roster ids are {PROVIDER_HELP}.",
                fix,
            )
        ]
    known = [p for p in value if isinstance(p, str)]
    repeated = sorted({p for p in known if known.count(p) > 1})
    if repeated:
        return [
            Problem(
                where,
                f"Agent {agent_id}'s provider list lists {repeated} more than once.",
                fix,
            )
        ]
    if not _is_text(org) or org not in orgs:
        return []  # the single-provider check already reports this
    allowed = org_providers(roster, org)
    if allowed is None:
        return []
    outside = [p for p in known if p not in allowed]
    if outside:
        return [
            Problem(
                where,
                f"Agent {agent_id}'s provider list names {outside}, which org "
                f"{org} does not list ({', '.join(allowed)}).",
                fix,
            )
        ]
    return []


def _provider_problems(
    agent_id: str, provider: str, org: object, roster: dict, orgs: frozenset
) -> list[Problem]:
    where = f"agent {agent_id}"
    fix = FIX_AGENT.format(agent=agent_id)
    # The subscription is always a valid id: only an org that lists it lets
    # an agent use it, and an agent with no org on it is still allowed.
    if provider != SUBSCRIPTION and not is_mappable(provider):
        return [
            Problem(
                where,
                f"Agent {agent_id} names provider {provider}, which has no "
                f"OpenCode provider id; known roster ids are {PROVIDER_HELP}.",
                fix,
            )
        ]
    if not _is_text(org):
        if provider == SUBSCRIPTION:
            return []
        return [Problem(where, f"Agent {agent_id} has no 'org'.", fix)]
    if org not in orgs:
        return [
            Problem(
                where,
                f"Agent {agent_id} names org {org}, which is not in the instance.",
                fix,
            )
        ]
    allowed = org_providers(roster, org)
    if allowed is None:
        return [
            Problem(
                where,
                f"Agent {agent_id} runs on {provider}, but org {org} has no "
                "provider list.",
                fix,
            )
        ]
    if provider not in allowed:
        return [
            Problem(
                where,
                f"Agent {agent_id} runs on {provider}, which is not in org "
                f"{org}'s provider list.",
                fix,
            )
        ]
    return []


def _tools_problems(
    agent_id: str, agent: dict, servers_of: Callable[[dict], Iterable[str]] | None
) -> list[Problem]:
    """An OpenCode agent may name only tools a run of its own folder reaches.

    The reachable set is the built-ins, the MCP servers the folder's configs
    declare and the connectors this engine maps to a server name. A roster
    tool outside it would be denied silently at run time, so the record is
    refused before the agent moves.

    Args:
        servers_of: the MCP server names an agent's folder declares. None
            reads none, so an MCP tool is reported until a caller that can
            read the folder says otherwise.
    """
    if agent.get("harness", "opencode") != "opencode":
        return []
    tools = [t for t in agent.get("allowed_tools") or [] if isinstance(t, str)]
    if not tools:
        return []
    servers = tuple(servers_of(agent)) if servers_of else ()
    unreachable = oc_permissions.unreachable_tools(tools, servers)
    if not unreachable:
        return []
    return [
        Problem(
            f"agent {agent_id}",
            f"Agent {agent_id} runs on opencode but names tools no run of its "
            f"folder can reach: {', '.join(unreachable)}. An MCP tool needs its "
            "server under mcp.servers in the folder's opencode.json.",
            FIX_AGENT.format(agent=agent_id),
        )
    ]


def _own_problems(
    roster: dict,
    agent_id: str,
    agent: object,
    orgs: frozenset,
    servers_of: Callable[[dict], Iterable[str]] | None = None,
) -> list[Problem]:
    where = f"agent {agent_id}"
    fix = FIX_AGENT.format(agent=agent_id)
    if not isinstance(agent, dict):
        return [Problem(where, f"Agent {agent_id} is not an object.", fix)]
    provider = agent.get("provider", SUBSCRIPTION)
    if not isinstance(provider, str):
        return [Problem(where, f"Agent {agent_id} has a non-text provider.", fix)]
    found = _provider_problems(agent_id, provider, agent.get("org"), roster, orgs)
    return (
        found
        + _providers_problems(agent_id, agent, agent.get("org"), roster, orgs)
        + _harness_problems(agent_id, agent, provider)
        + _tools_problems(agent_id, agent, servers_of)
    )


# --[ 4. public API ]----------------------------------------------------------
#
# What doctor, delegate and spawn call. Everything above is private.


def _agents(roster: dict) -> dict:
    agents = roster.get("agents", {})
    return agents if isinstance(agents, dict) else {}


def _not_a_roster() -> list[Problem]:
    return [Problem("roster", "The roster is not an object.", "fix roster.json")]


def roster_problems(
    roster: dict,
    orgs: Iterable[str],
    servers_of: Callable[[dict], Iterable[str]] | None = None,
) -> list[Problem]:
    """Every provider-policy problem in the whole roster.

    Args:
        roster: The parsed roster. Malformed input yields Problems.
        orgs: Org names the instance defines.
        servers_of: the MCP server names an agent's folder declares (see
            _tools_problems).

    Returns:
        Problems for the org lists and, per agent, for its provider. Empty
        when the roster is sound.
    """
    if not isinstance(roster, dict):
        return _not_a_roster()
    known_orgs = frozenset(orgs)
    found = _all_list_problems(roster, known_orgs)
    if not isinstance(roster.get("providers", {}), dict):
        found.append(
            Problem(
                "providers",
                "The roster's 'providers' is not an object.",
                "edit providers in the instance roster.json",
            )
        )
    if not isinstance(roster.get("agents", {}), dict):
        found.append(
            Problem(
                "agents", "The roster's 'agents' is not an object.", "fix roster.json"
            )
        )
    for agent_id, agent in _agents(roster).items():
        found.extend(_own_problems(roster, agent_id, agent, known_orgs, servers_of))
    return found


def agent_problems(
    roster: dict,
    agent_id: str,
    orgs: Iterable[str],
    servers_of: Callable[[dict], Iterable[str]] | None = None,
) -> list[Problem]:
    """The problems that belong to one agent.

    Args:
        roster: The parsed roster.
        agent_id: Roster id, e.g. "planner@acme".
        orgs: Org names the instance defines.
        servers_of: the MCP server names an agent's folder declares.

    Returns:
        The agent's own problems plus the shape problems of its org's list.
        One Problem if the agent is unknown.
    """
    if not isinstance(roster, dict):
        return _not_a_roster()
    agents = _agents(roster)
    if agent_id not in agents:
        return [
            Problem(
                f"agent {agent_id}",
                f"Agent {agent_id} is not in the roster.",
                "use an agent id listed in the instance roster.json",
            )
        ]
    agent = agents[agent_id]
    known_orgs = frozenset(orgs)
    found = _own_problems(roster, agent_id, agent, known_orgs, servers_of)
    org = agent.get("org") if isinstance(agent, dict) else None
    lists = _org_lists(roster)
    if _is_text(org) and org in known_orgs and org in lists:
        found.extend(_list_problems(org, lists[org], known_orgs))
    return found


def refuse_if_violating(
    roster: dict,
    agent_id: str,
    orgs: Iterable[str],
    servers_of: Callable[[dict], Iterable[str]] | None = None,
) -> None:
    """Raise when the agent's own roster record breaks the policy.

    Args:
        roster: The parsed roster.
        agent_id: Roster id of the agent about to run.
        orgs: Org names the instance defines.
        servers_of: the MCP server names an agent's folder declares.

    Raises:
        ProviderPolicyError: with the first problem's message and fix.
    """
    found = agent_problems(roster, agent_id, orgs, servers_of)
    if found:
        raise ProviderPolicyError(f"{found[0].message} Fix: {found[0].fix}.")


# --[ content that crosses orgs ]----------------------------------------------
#
# The walk reads the target's org. What is sent was written in the caller's, so
# that org has a say too. The orchestrator's org is the hub every org reports
# to: what it sends is the operator's own routing.


def crossing_refusal(
    loaded, roster: dict, target_org: str | None, provider: str, cwd: Path | None
) -> str | None:
    """Why text written in `cwd` may not reach `provider` for `target_org`."""
    source = loaded.org_of(cwd) if cwd else None
    hub = loaded.orchestrator["id"].rpartition("@")[2]
    if source is None or source in (target_org, hub):
        return None
    where = f"from org {source} to org {target_org}"
    if provider not in (org_providers(roster, source) or []):
        return f"{where}: {provider} is not in {source}'s provider list."
    if provider == "copilot":
        return f"{where}: a Copilot seat serves only its own org."
    if (
        provider == SUBSCRIPTION
        and target_org != hub
        and loaded.claude_config_dir(source) != loaded.claude_config_dir(target_org)
    ):
        return f"{where}: the two orgs use different Claude logins."
    return None
