# ----------------------------------------------------------------------------
#  FILE     instance.py
#  PURPOSE  Find and read the operator's private instance; nothing else may.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      The engine knows roles; everything personal (names, orgs, paths,
#           prompts, approvals) lives in a private instance repo. This is
#           the one door between them.
#  READ     One pointer only: ~/.config/retinue/instance, a symlink to the
#           instance repo. No env var: systemd units and Remote Control
#           services don't inherit the shell's environment.
#  GOTCHA   Engine modules call current_or_exit() at import time, so a
#           missing pointer stops a CLI with a readable message instead of
#           a traceback. Tests repoint POINTER in conftest before importing.
# ----------------------------------------------------------------------------
"""The operator's instance: profile, roster, roles, prompts.

Usage:
    python3 bin/instance.py check     # verify the pointer and bin symlink
"""

import json
import logging
import os
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from string import Template
from zoneinfo import ZoneInfo

import agent_manifest
import product
import release
import state_paths
import workflow

import roles

logger = logging.getLogger("instance")

DEFAULT_POINTER = product.pointer()
POINTER = DEFAULT_POINTER
ENGINE_HOME = Path(__file__).resolve().parent.parent

REQUIRED_KEYS = ("operator", "orgs", "orchestrator", "unit_prefix", "services")
ENGINE_TOOLSETS = ENGINE_HOME / "toolsets.json"
DEFAULT_IP_CLASS = "private"
# The login an org gets when instance.json names no claude_config_dir.
DEFAULT_CLAUDE_DIR = Path.home() / ".claude"
# One refusal for every OpenCode entry point, so the fix is the same sentence
# wherever the hole shows up.
OPENCODE_MISSING = (
    "opencode not found: set `opencode.bin` in instance.json or put opencode on PATH"
)


class InstanceError(Exception):
    """The instance is missing, unreadable or incomplete."""


def resolve_pointer(pointer: Path) -> Path:
    if not pointer.exists():
        what = "broken" if pointer.is_symlink() else "missing"
        raise InstanceError(
            f"Instance pointer {pointer} is {what}. Create it with: "
            f"mkdir -p {pointer.parent} && ln -sfn <your-instance-repo> {pointer}"
        )
    return pointer.resolve()


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise InstanceError(f"Cannot read {path}: {exc}") from exc


# --[ overrides ]--------------------------------------------------------------
#
# `overrides` declares names the instance and the engine both offer on
# purpose (`role:<n>`, `skill:<n>`); see roles.pick for the lookup order.
# instance.json `packs` is refused: packs are retired (dissolve-packs), and
# a silently ignored key would leave roles and skills missing with no signal.

OVERRIDE_KINDS = ("role", "skill")
PACKS_RETIRED = (
    "instance.json lists `packs`, which are retired (dissolve-packs): an "
    "add-on now lives in the agent repo that runs it, described by its "
    "agent.json (role_md, skills/, gated_scripts). Move it there, then remove "
    "`packs` from instance.json"
)


def refuse_packs(data: dict) -> None:
    """Refuse an instance.json that still has the retired `packs` key.

    Raises:
        InstanceError: `packs` is present, even empty.
    """
    if "packs" in data:
        raise InstanceError(PACKS_RETIRED)


def read_overrides(data: dict) -> tuple:
    """The declared overrides, each `role:<name>` or `skill:<name>`.

    Raises:
        InstanceError: `overrides` is not a list of such entries.
    """
    listed = data.get("overrides", [])
    if not isinstance(listed, list):
        raise InstanceError('overrides must be a list like ["skill:<name>"]')
    for entry in listed:
        kind, _, name = entry.partition(":") if isinstance(entry, str) else ("", "", "")
        if kind not in OVERRIDE_KINDS or not name:
            raise InstanceError(
                f"overrides: {entry!r} is not role:<name> or skill:<name>"
            )
    return tuple(listed)


def overrides_at(home: Path) -> tuple:
    """The overrides of the instance at `home`; none without instance.json.

    A roster read on its own (tests, a roster file in a temp folder) has no
    instance.json next to it and so no overrides.

    Raises:
        InstanceError: instance.json is unreadable, lists `packs`, or has
            malformed overrides.
    """
    path = Path(home) / "instance.json"
    if not path.exists():
        return ()
    data = _read_json(path)
    refuse_packs(data)
    return read_overrides(data)


# --[ toolsets ]---------------------------------------------------------------
#
# An agent may name tool bundles instead of listing tools. Expansion happens
# here, once, so delegate.py, the doctor and every other reader see one list.
# The roster file itself is never rewritten with the expansion.


def expand_toolsets(roster: dict) -> dict:
    """Return the roster with each agent's toolsets merged into allowed_tools.

    Raises:
        InstanceError: an unknown toolset, or an instance bundle that
            redefines an engine one.
    """
    engine = _read_json(ENGINE_TOOLSETS)
    extra = roster.get("toolsets", {})
    clash = sorted(set(engine) & set(extra))
    if clash:
        raise InstanceError(
            f"Instance toolsets redefine engine ones: {', '.join(clash)}"
        )
    bundles = {**engine, **extra}
    for agent_id, agent in roster["agents"].items():
        names = agent.get("toolsets", [])
        unknown = [name for name in names if name not in bundles]
        if unknown:
            raise InstanceError(
                f"{agent_id} names unknown toolsets: {', '.join(unknown)}"
            )
        tools = list(agent.get("allowed_tools", []))
        for name in names:
            for tool in bundles[name]:
                if tool not in tools:
                    tools.append(tool)
        if names:
            agent["allowed_tools"] = tools
    return roster


# `{pack}` and `{pack:<name>}` belonged to the retired packs.
PACK_PLACEHOLDER = re.compile(r"\{pack(?::[^}]*)?\}")


def expand_placeholders(roster: dict) -> dict:
    """Return the roster with `{engine}` resolved.

    Runs after role defaults and toolsets are merged, over an agent's whole
    `allowed_tools`, wherever the placeholder came from: the agent's own
    entry, a role default, or a toolset bundle. One substitution, one place,
    so no consumer resolves it twice.

    Raises:
        InstanceError: a tool still names a pack (`{pack}`, `{pack:<name>}`).
    """
    for agent_id, agent in roster["agents"].items():
        tools = agent.get("allowed_tools")
        if not tools:
            continue
        expanded = []
        for tool in tools:
            if PACK_PLACEHOLDER.search(tool):
                raise InstanceError(
                    f"{agent_id}: {tool} names a pack, and packs are retired "
                    "(dissolve-packs); use the script's path in the agent's repo"
                )
            expanded.append(tool.replace("{engine}", str(ENGINE_HOME)))
        agent["allowed_tools"] = expanded
    return roster


# --[ skills ]-----------------------------------------------------------------
#
# Skills resolve like roles: the instance's `skills/`, then the engine's
# (roles.pick); an agent's own repo `skills/` lies between the two for that
# agent (agent_skill_sources). Linking and the doctor ask here which folder
# a name resolves to.


# Skills the engine once shipped. Rosters still list them, so a listed one that
# no source offers is dropped instead of refusing the instance.
RETIRED_SKILLS = ("learn",)


@dataclass(frozen=True)
class SkillSource:
    """Where one skill name resolved: its folder and its source label."""

    folder: Path
    source: str


def engine_dir(home: Path | None = None) -> Path:
    """The engine folder links name (D7): `<opt>/engine/current` when the
    instance at `home` (else the pointer's) adopts one, else ENGINE_HOME."""
    path = Path(home) / release.FILE_NAME if home else None
    return release.stable_dir("engine", ENGINE_HOME, path)


def _skills_under(base: Path) -> dict:
    return {
        name: base / "skills" / name
        for name in roles.offered(base, "skills", "SKILL.md")
    }


def skill_sources(home: Path | None, overrides: tuple | list = ()) -> dict:
    """Every skill name and where it resolves, instance, then engine.

    Raises:
        InstanceError: a name offered twice without an override.
    """
    offers = [
        ("instance", _skills_under(Path(home)) if home else {}),
        ("engine", _skills_under(engine_dir(home))),
    ]
    try:
        chosen = roles.pick("skill", offers, overrides)
    except roles.RoleError as exc:
        raise InstanceError(str(exc)) from exc
    return {
        name: SkillSource(folder, source) for name, (source, folder) in chosen.items()
    }


def agent_skill_sources(sources: dict, agent_home: Path) -> dict:
    """`sources` with the agent repo's own `skills/<name>/SKILL.md` laid over.

    An agent's own skill wins over the engine's, never over the
    instance's (dissolve-packs: instance, the agent's own repo, engine).
    """
    merged = dict(sources)
    for name, folder in _skills_under(Path(agent_home).expanduser()).items():
        if name in sources and sources[name].source == "instance":
            continue
        merged[name] = SkillSource(folder, "agent")
    return merged


def skill_roots(home: Path | None) -> list:
    """Every shared `skills/` folder a link may point into: instance, engine.

    An agent's own `skills/` is added per agent by link_skills.
    """
    roots = [Path(home) / "skills"] if home else []
    # The running engine's too: links made before adoption point there.
    return roots + list(
        dict.fromkeys([engine_dir(home) / "skills", ENGINE_HOME / "skills"])
    )


def validate_skills(roster: dict, sources: dict | None = None) -> dict:
    """Refuse skill names no source offers, and drop the retired ones.

    Args:
        sources: skill_sources() output; None means engine skills only.

    Raises:
        InstanceError: an agent lists an unknown skill.
    """
    available = skill_sources(None) if sources is None else sources
    for agent_id, agent in roster["agents"].items():
        own = agent_skill_sources(available, Path(agent.get("home", "~/.nowhere")))
        if "skills" in agent:
            agent["skills"] = [
                n for n in agent["skills"] if n in own or n not in RETIRED_SKILLS
            ]
        unknown = [name for name in agent.get("skills", []) if name not in own]
        if unknown:
            raise InstanceError(
                f"{agent_id} names unknown skills: {', '.join(unknown)}"
            )
    return roster


def validate_roles(roster: dict, catalog: dict) -> dict:
    """Refuse agents whose role is not in the role catalog.

    Raises:
        InstanceError: an agent names a role the catalog doesn't have.
    """
    valid = ", ".join(sorted(catalog))
    for agent_id, agent in roster["agents"].items():
        if "role" not in agent:
            raise InstanceError(
                f"{agent_id} has no role; recruit.py writes it from the repo's "
                f"{agent_manifest.FILENAME}. Valid: {valid}"
            )
        if agent["role"] not in catalog:
            raise InstanceError(
                f"{agent_id} has unknown role {agent['role']!r}. Valid: {valid}"
            )
    return roster


def _union(first: tuple | list, second: tuple | list) -> list:
    # Order kept, duplicates dropped: role entries first, then the agent's.
    return list(dict.fromkeys([*first, *second]))


def merge_role_defaults(
    roster: dict, catalog: dict, manifests: dict | None = None
) -> dict:
    """Return the roster with each agent's role defaults merged in.

    Toolsets and skills are the union of the role's and the agent's. An
    agent's own allowed_tools and max_turns win and are never widened.

    A manifest's `defaults` are never merged here: an agent writes its own
    home, so a live merge would let it grant itself tools. `recruit.py`
    copies them into the roster entry, where the operator sees them, and the
    doctor reports drift (design: freeze at recruit). Only the manifest's
    description fills an entry that has none.
    """
    manifests = manifests or {}
    for agent_id, agent in roster["agents"].items():
        found = manifests.get(agent_id)
        if found and found.description and "description" not in agent:
            agent["description"] = found.description
        role = catalog.get(agent["role"])
        if role is None:
            continue
        agent["toolsets"] = _union(role.toolsets, agent.get("toolsets", []))
        skills = _union(role.skills, agent.get("skills", []))
        if skills:
            agent["skills"] = skills
        if "allowed_tools" not in agent and role.allowed_tools is not None:
            agent["allowed_tools"] = list(role.allowed_tools)
        if "max_turns" not in agent and role.max_turns is not None:
            agent["max_turns"] = role.max_turns
    return roster


def _home_of(agent: dict) -> Path | None:
    home = agent.get("home")
    return Path(home).expanduser() if isinstance(home, str) and home else None


def read_manifests(roster: dict, catalog: dict, leave_out=None) -> dict:
    """Each agent's `agent.json`, checked against its roster entry.

    The roster entry names the role (recruit.py writes it); the manifest
    must agree, or the agent is refused. A `role_md` adds a role named after
    the manifest to `catalog`, for that agent only.

    Args:
        leave_out: called (agent id, why) for a broken manifest in lenient
            mode; None is strict.

    Returns:
        {agent id: Manifest} for the agents whose home holds one.

    Raises:
        InstanceError: strict and a manifest is broken, or a role clash.
    """
    found: dict = {}
    owners: dict = {}

    # An agent can edit its own home, so nothing a manifest says may stop
    # the gate from loading: lenient mode leaves that one agent out.
    def refuse(agent_id: str, why: str) -> None:
        if leave_out is None:
            raise InstanceError(f"{agent_id}: {why}")
        leave_out(agent_id, why)
        found.pop(agent_id, None)

    for agent_id, agent in list(roster["agents"].items()):
        home = _home_of(agent)
        if home is None:
            continue
        try:
            manifest = agent_manifest.load(home)
        except agent_manifest.ManifestError as exc:
            refuse(agent_id, f"its manifest is broken: {exc}")
            continue
        if manifest is None:
            continue
        if manifest.role_md is not None:
            try:
                role = roles.agent_role(manifest, catalog, agent.get("role_flags"))
            except roles.RoleError as exc:
                refuse(agent_id, str(exc))
                continue
            catalog[role.name] = role
            owners[role.name] = agent_id
            wanted = role.name
        else:
            wanted = manifest.role
        named = agent.get("role")
        if named != wanted:
            refuse(
                agent_id,
                f"the roster names role {named!r} but its "
                f"{agent_manifest.FILENAME} gives {wanted!r}; recruit again "
                "to accept the change",
            )
            continue
        found[agent_id] = manifest
    for agent_id, agent in list(roster["agents"].items()):
        owner = owners.get(agent.get("role"))
        if owner is not None and owner != agent_id:
            refuse(
                agent_id,
                f"role {agent['role']!r} belongs to {owner}'s repo and no other "
                "agent can use it",
            )
    return found


def load_catalog(home: Path, overrides: tuple | list = ()) -> dict:
    """The role catalog for the instance at `home`, as InstanceError on failure."""
    try:
        return roles.load_catalog(ENGINE_HOME, home, overrides)
    except roles.RoleError as exc:
        raise InstanceError(str(exc)) from exc


def read_roster(path: Path) -> dict:
    """A roster file with its roles, toolsets and skills checked.

    Overrides come from the instance.json next to the roster; without one,
    there are none.
    """
    roster, _, _ = build_roster(path, overrides_at(path.parent))
    return roster


def build_roster(
    path: Path,
    overrides: tuple | list,
    catalog: dict | None = None,
    lenient: bool = False,
) -> tuple:
    """The checked roster, and the agents left out for a broken manifest.

    Args:
        catalog: the role catalog to check against; roles carried by agent
            repos' manifests are added to it. None builds a fresh one.
        lenient: leave out an agent whose manifest is broken instead of
            refusing the roster; for the gate only.

    Returns:
        (roster, {agent id: why it was left out}, {agent id: Manifest}).
    """
    if catalog is None:
        catalog = load_catalog(path.parent, overrides)
    roster = _read_json(path)
    dropped: dict = {}

    def leave_out(agent_id: str, why: str) -> None:
        roster["agents"].pop(agent_id)
        dropped[agent_id] = why

    manifests = read_manifests(roster, catalog, leave_out if lenient else None)
    # A session's box hides other orgs' repos, and with them the roles those
    # repos carry. Such an agent can't run from there anyway.
    if os.environ.get(product.env("SESSION_BOX")):
        hidden = set()
        for agent_id, agent in list(roster["agents"].items()):
            home = _home_of(agent)
            if agent.get("role") not in catalog and home and not home.is_dir():
                hidden.add(agent.get("role"))
                leave_out(agent_id, "its repo is hidden from this session's box")
        # A visible agent may share such a role.
        for agent_id, agent in list(roster["agents"].items()):
            if agent.get("role") in hidden - set(catalog):
                leave_out(agent_id, "its role is in a repo this box hides")
    roster = validate_roles(roster, catalog)
    roster = merge_role_defaults(roster, catalog, manifests)
    roster = expand_toolsets(roster)
    roster = expand_placeholders(roster)
    roster = validate_skills(roster, skill_sources(path.parent, overrides))
    return roster, dropped, manifests


def read_roster_raw(path: Path) -> dict:
    """The roster as written, after the loader has validated it.

    For the one script that edits the file (`recruit`): a roster read
    through the loader carries its role defaults and expanded toolsets,
    and writing that back would rewrite the operator's hand-kept file.

    Raises:
        InstanceError: the roster is invalid, exactly as read_roster does.
    """
    read_roster(path)
    return _read_json(path)


def _validate_services(
    data: dict, roster: dict, catalog: dict, dropped: dict | None = None
) -> None:
    # A service binding `services.<role>` must point at an agent of that role.
    # A binding to an agent left out for a broken manifest (lenient, the
    # gate) is skipped: that service is down, the rest of the instance is not.
    for name, binding in data["services"].items():
        if "agent" not in binding:
            raise InstanceError(f"services.{name} has no `agent`")
        agent_id = binding["agent"]
        if dropped and agent_id in dropped:
            continue
        if name not in catalog:
            raise InstanceError(f"services.{name} is not a role in the catalog")
        agent = roster["agents"].get(agent_id)
        if agent is None:
            raise InstanceError(f"services.{name} names unknown agent {agent_id}")
        if agent["role"] != name:
            raise InstanceError(
                f"services.{name} binds {agent_id}, whose role is "
                f"{agent['role']!r}, not {name!r}"
            )


def _validate_opencode(data: dict) -> None:
    # Only the shape here: whether the named file exists is the caller's
    # question, asked through Instance.opencode_bin().
    block = data.get("opencode")
    if block is None:
        return
    if not isinstance(block, dict):
        raise InstanceError("opencode must be an object")
    declared = block.get("bin")
    if declared is not None and (not isinstance(declared, str) or not declared):
        raise InstanceError("opencode.bin must be a path")
    search = block.get("websearch")
    if search is not None and (not isinstance(search, str) or not search):
        raise InstanceError("opencode.websearch must be a provider name")


def _validate_scoped_clis(data: dict) -> None:
    # {"<program>": ["<org>", ...]}: the gate lets that CLI run only in
    # sessions under those orgs. Absent means no CLI is scoped.
    block = data.get("scoped_clis")
    if block is None:
        return
    if not isinstance(block, dict):
        raise InstanceError('scoped_clis must be an object like {"<cli>": ["<org>"]}')
    known = set(data.get("orgs") or {})
    for program, orgs in block.items():
        if not program or "/" in program or not isinstance(orgs, list) or not orgs:
            raise InstanceError(
                f"scoped_clis.{program}: needs a plain program name and a "
                "non-empty list of orgs"
            )
        for org in orgs:
            if not isinstance(org, str) or org not in known:
                raise InstanceError(
                    f"scoped_clis.{program}: {org!r} is not an org of this instance"
                )


def _validate_org_workflow(org: str, record: dict | None) -> None:
    problems = workflow.validate_workflow((record or {}).get("workflow"))
    if problems:
        raise InstanceError(f"orgs.{org}.{problems[0]}")


class Instance:
    """One loaded instance. Read-only: the engine never writes these files."""

    def __init__(self, home: Path, lenient: bool = False) -> None:
        """Read and check the instance at `home`.

        Args:
            lenient: leave out an agent whose manifest is broken instead of
                refusing the instance; for the gate only. What was left out
                is in `dropped_agents`.
        """
        self.home = home
        data = _read_json(home / "instance.json")
        if "roles" in data and "services" not in data:
            raise InstanceError(
                f"{home / 'instance.json'}: key `roles` was renamed to `services`"
            )
        missing = [key for key in REQUIRED_KEYS if key not in data]
        if missing:
            raise InstanceError(f"{home / 'instance.json'} lacks: {', '.join(missing)}")
        self.data = data
        self.operator = data["operator"]
        self.orchestrator = data["orchestrator"]
        refuse_packs(data)
        self.overrides = read_overrides(data)
        self.catalog = load_catalog(home, self.overrides)
        # {agent id: Manifest}; agent repos' own roles join self.catalog.
        self.roster, self.dropped_agents, self.manifests = build_roster(
            home / "roster.json",
            self.overrides,
            catalog=self.catalog,
            lenient=lenient,
        )
        _validate_services(data, self.roster, self.catalog, self.dropped_agents)
        _validate_opencode(data)
        _validate_scoped_clis(data)
        for org in data["orgs"]:
            self.declared_tracker(org)
            _validate_org_workflow(org, data["orgs"][org])
        self.local_mcp()
        self.memory_orgs()
        brief_path = home / "brief.json"
        self.brief = _read_json(brief_path) if brief_path.exists() else {}

    def declared_tracker(self, org: str) -> dict | None:
        """Return the declaration, including unapproved ones for the doctor."""
        entry = self.data["orgs"].get(org) or {}
        if "tracker" not in entry:
            return None
        record = entry["tracker"]
        key = f"orgs.{org}.tracker"
        if not isinstance(record, dict) or record.get("kind") not in ("jira", "linear"):
            raise InstanceError(f"{key}.kind must be jira or linear")
        if (
            not isinstance(record.get("workspace"), str)
            or not record["workspace"].strip()
        ):
            raise InstanceError(f"{key}.workspace must name the workspace")
        teams = record.get("teams")
        if not isinstance(teams, list) or not all(
            isinstance(t, str) and t.strip() for t in teams
        ):
            raise InstanceError(f"{key}.teams must be a list of team names")
        if "approved" in record:
            approval = record["approved"]
            if (
                not isinstance(approval, dict)
                or not isinstance(approval.get("by"), str)
                or not approval["by"].strip()
            ):
                raise InstanceError(f"{key}.approved.by must name the approver")
            try:
                date.fromisoformat(approval.get("on"))
            except (TypeError, ValueError) as exc:
                raise InstanceError(f"{key}.approved.on must be an ISO date") from exc
        return record

    def tracker(self, org: str) -> dict | None:
        """Hosted tracker usable by this org's planner, if approved."""
        record = self.declared_tracker(org)
        return record if record and record.get("approved") else None

    def agent(self, agent_id: str) -> dict:
        agents = self.roster["agents"]
        if agent_id not in agents:
            valid = ", ".join(sorted(agents))
            raise InstanceError(f"Unknown agent {agent_id!r}. Valid: {valid}")
        return agents[agent_id]

    def skill_sources(self) -> dict:
        """Every skill name and the folder the lookup chose (SkillSource)."""
        return skill_sources(self.home, self.overrides)

    def agent_skill_sources(self, agent_id: str) -> dict:
        """skill_sources() as one agent sees it: its own repo's skills too."""
        home = Path(self.roster["agents"][agent_id]["home"]).expanduser()
        return agent_skill_sources(self.skill_sources(), home)

    def skill_roots(self) -> list:
        """Every source's `skills/` folder, for linking and its clean-up."""
        return skill_roots(self.home)

    def role_flag(self, agent: dict, flag: str) -> bool:
        # Scripts ask "is this agent a persona / dev task / always-on?" here,
        # never by comparing the role name.
        return bool(getattr(self.catalog[agent["role"]], flag))

    def local_mcp(self) -> dict:
        """MCP servers whose writes stay on this machine, as the operator named them.

        `{server: {"by": "operator", "on": <ISO date>, "gated": [word, ...]}}`.
        The gate leaves their tools undrafted except those whose words match
        `gated`. Only the operator edits this key.

        Raises:
            InstanceError: a malformed entry.
        """
        declared = self.data.get("local_mcp")
        if declared is None:
            return {}
        if not isinstance(declared, dict):
            raise InstanceError("local_mcp must be an object of servers")
        for name, entry in declared.items():
            key = f"local_mcp.{name}"
            if not re.fullmatch(r"[A-Za-z0-9-]+", name):
                raise InstanceError(
                    f"{key}: server names use letters, digits and dashes"
                )
            if not isinstance(entry, dict) or entry.get("by") != "operator":
                raise InstanceError(f"{key}.by must be operator")
            try:
                date.fromisoformat(entry.get("on"))
            except (TypeError, ValueError) as exc:
                raise InstanceError(f"{key}.on must be an ISO date") from exc
            gated = entry.get("gated", [])
            if not isinstance(gated, list) or not all(
                isinstance(w, str) and re.fullmatch(r"[a-z0-9]+", w) for w in gated
            ):
                raise InstanceError(f"{key}.gated must be a list of lowercase words")
        return dict(declared)

    def memory_orgs(self) -> tuple[str, ...]:
        """The orgs whose agents' sessions are captured; none unless set.

        `"memory": {"orgs": ["<org>"]}` in instance.json.

        Raises:
            InstanceError: not that shape, or an org the instance lacks.
        """
        block = self.data.get("memory", {})
        orgs = block.get("orgs", []) if isinstance(block, dict) else None
        if not isinstance(orgs, list) or not all(
            isinstance(o, str) and o in self.data["orgs"] for o in orgs
        ):
            raise InstanceError('memory must be {"orgs": [<org of this instance>]}')
        return tuple(orgs)

    def scoped_clis(self) -> dict:
        """{program: [org, ...]} for the CLIs the gate keeps to some orgs."""
        return dict(self.data.get("scoped_clis") or {})

    def shared_config(self) -> tuple[str, ...]:
        """Folders under ~/.config every OpenCode account links to.

        OpenCode accounts get their own XDG_CONFIG_HOME, and every tool a
        session runs inherits it; a CLI logged in under ~/.config (twg, gh)
        would see no login. Names only: no path, never `opencode` itself,
        whose isolation is the point of the account.
        """
        names = self.data.get("shared_config", [])
        if not isinstance(names, list):
            raise InstanceError("shared_config must be a list of folder names")
        for name in names:
            if (
                not isinstance(name, str)
                or not name
                or "/" in name
                or name in (".", "..", "opencode")
            ):
                raise InstanceError(
                    f"shared_config: {name!r} is not a plain folder name"
                )
        return tuple(names)

    def service(self, name: str) -> dict:
        # Paths in service bindings may use ~; callers get them expanded.
        binding = dict(self.data["services"][name])
        for key, value in binding.items():
            if isinstance(value, str) and value.startswith("~"):
                binding[key] = str(Path(value).expanduser())
            elif isinstance(value, list):
                binding[key] = [
                    str(Path(v).expanduser()) if v.startswith("~") else v for v in value
                ]
        return binding

    def timezone(self) -> ZoneInfo:
        return ZoneInfo(self.operator["timezone"])

    def ip_class(self, org: str) -> str:
        return self.data["orgs"].get(org, {}).get("ip", DEFAULT_IP_CLASS)

    def persona_titles(self, org: str) -> bool:
        """Whether an org's session titles may lead with a persona (default: no).

        Only an org that opts in gets persona titles; every other org's
        titles lead with the roster id (casts spec).
        """
        return self.data["orgs"].get(org, {}).get("persona_titles") is True

    # --[ claude accounts ]----------------------------------------------------
    #
    # The one place that knows which Claude login an org runs on. Callers
    # export the result as CLAUDE_CONFIG_DIR; none of them re-derive it.

    def claude_config_dir(self, org: str) -> Path:
        declared = self.data["orgs"].get(org, {}).get("claude_config_dir")
        return Path(declared).expanduser() if declared else DEFAULT_CLAUDE_DIR

    def claude_config_dir_for(self, agent_id: str) -> Path:
        # Agent ids are `<name>@<org>`; a repo without an agent uses the
        # same form (spawn.resolve_target builds it).
        return self.claude_config_dir(agent_id.rpartition("@")[2])

    def claude_config_dirs(self) -> list:
        """Every directory a session may run under, default first, no repeats."""
        dirs = [DEFAULT_CLAUDE_DIR]
        for org in self.data["orgs"]:
            found = self.claude_config_dir(org)
            if found not in dirs:
                dirs.append(found)
        return dirs

    def unit_prefix(self) -> str:
        return self.data["unit_prefix"]

    # --[ publishing ]---------------------------------------------------------
    #
    # `publish` is optional: no key, nothing may be exported. bin/publish.py
    # reads it; the deny-list beside instance.json is the other half.

    def _publish(self) -> dict:
        block = self.data.get("publish") or {}
        if not isinstance(block, dict):
            raise InstanceError("publish must be an object")
        return block

    def publish_allowed(self) -> set:
        """The resolved repo paths `publish export` may export."""
        listed = self._publish().get("allowed", [])
        if not isinstance(listed, list) or not all(
            isinstance(item, str) and item for item in listed
        ):
            raise InstanceError("publish.allowed must be a list of paths")
        return {Path(item).expanduser().resolve() for item in listed}

    def publish_identity(self) -> dict | None:
        """{name, email} of the public commit, or None when unset."""
        identity = self._publish().get("identity")
        if identity is None:
            return None
        if not (
            isinstance(identity, dict)
            and all(
                isinstance(identity.get(k), str) and identity[k].strip()
                for k in ("name", "email")
            )
        ):
            raise InstanceError("publish.identity must be {name, email}")
        return {"name": identity["name"], "email": identity["email"]}

    # --[ the opencode binary ]------------------------------------------------
    #
    # One resolution for every entry point (delegate, spawn, the server, the
    # account wrapper, the unit installer). A machine may keep OpenCode only
    # under a versioned folder; naming it here beats a PATH symlink that an
    # upgrade quietly breaks.

    def opencode_websearch(self) -> str | None:
        """The web search provider OpenCode runs may use, None when off.

        `opencode.websearch` in instance.json: "random", or a provider name
        (exa, parallel, firecrawl, tavily, tinyfish). Off by default, since
        the queries leave the machine for that service.
        """
        return (self.data.get("opencode") or {}).get("websearch")

    def opencode_bin(self) -> Path | None:
        """The OpenCode executable, or None when nothing resolves.

        Returns:
            The absolute path of `opencode.bin` when instance.json names one,
            else the first `opencode` on PATH, else None.

        Raises:
            InstanceError: `opencode.bin` is not an absolute path, or names a
                file that is missing or not executable. Falling back to PATH
                would run a different version than the operator named.
        """
        declared = (self.data.get("opencode") or {}).get("bin")
        if declared:
            path = Path(declared).expanduser()
            if not path.is_absolute():
                raise InstanceError(
                    f"opencode.bin must be an absolute path: {declared}"
                )
            if not path.is_file() or not os.access(path, os.X_OK):
                raise InstanceError(
                    f"opencode.bin {path} is not an executable file; "
                    "fix `opencode.bin` in instance.json"
                )
            return path
        found = shutil.which("opencode")
        # which() echoes a relative PATH entry; every caller wants an absolute.
        return Path(os.path.abspath(found)) if found else None

    def repo_root(self) -> Path:
        return Path(self.data.get("repo_root", "~/repo")).expanduser()

    # --[ knowledge ]----------------------------------------------------------
    #
    # Git Markdown is the wiki (docs/ROADMAP.md, 2026-11-16). One org's roots
    # are the repositories bin/knowledge.py may read for it, declared in
    # `orgs.<org>.knowledge`; an org that names none has no knowledge project.

    def knowledge_roots(self, org: str) -> list[Path]:
        entry = self.data["orgs"].get(org) or {}
        declared = entry.get("knowledge")
        if declared is None:
            declared = []
        if not isinstance(declared, list):
            raise InstanceError(f"orgs.{org}.knowledge must be a list of paths")
        found = []
        for item in declared:
            if isinstance(item, Path):
                found.append(item)
            elif isinstance(item, str) and item:
                found.append(Path(item).expanduser())
            else:
                raise InstanceError(f"orgs.{org}.knowledge must be a list of paths")
        return found

    def knowledge_projects(self) -> list[str]:
        return sorted(org for org in self.data["orgs"] if self.knowledge_roots(org))

    def all_knowledge_roots(self) -> list[Path]:
        return [
            root
            for org in self.knowledge_projects()
            for root in self.knowledge_roots(org)
        ]

    def state_root(self) -> Path:
        """Where runtime state lives: see bin/state_paths.py."""
        return state_paths.state_root(self.home)

    def knowledge_proposals(self) -> Path:
        block = self.data.get("knowledge") or {}
        if not isinstance(block, dict):
            raise InstanceError("knowledge must be an object")
        declared = block.get("proposals")
        if declared is not None and not isinstance(declared, str):
            raise InstanceError("knowledge.proposals must be a path")
        if declared:
            return Path(declared).expanduser()
        return self.state_root() / "knowledge-proposals"

    # --[ instructions ]-------------------------------------------------------
    #
    # Design D9: a byte budget for the orchestrator's flattened instructions,
    # ratcheted down as rarely used procedures move into cards.

    def instructions_max_bytes(self) -> int | None:
        """The orchestrator's flattened instructions budget, or None.

        Raises:
            InstanceError: `instructions` is not an object, or its
                `max_bytes` is set but not a positive integer.
        """
        block = self.data.get("instructions") or {}
        if not isinstance(block, dict):
            raise InstanceError("instructions must be an object")
        value = block.get("max_bytes")
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise InstanceError("instructions.max_bytes must be a positive integer")
        return value

    def org_of(self, cwd: Path) -> str | None:
        """Return the org that owns a working directory, or None.

        Args:
            cwd: any directory; it is resolved here.

        Returns:
            The org of the agent whose home holds cwd (longest home wins),
            else the first folder under the repo root, else None.
        """
        cwd = Path(cwd).resolve()
        # Longest home wins: an agent's repo may sit inside another's.
        best, best_depth = None, -1
        for agent_id, agent in self.roster["agents"].items():
            # No home must not mean "here": Path("") resolves to the cwd.
            if not agent.get("home"):
                continue
            home = Path(agent["home"]).expanduser().resolve()
            inside = cwd == home or home in cwd.parents
            if inside and len(home.parts) > best_depth:
                best, best_depth = agent_id, len(home.parts)
        if best is not None:
            return best.rpartition("@")[2]
        # Not an agent's repo: the org is the first folder under the repo
        # root, as spawn.resolve_target does. A worktree sits under it too.
        repo_root = self.repo_root().resolve()
        if repo_root in cwd.parents:
            return cwd.relative_to(repo_root).parts[0]
        return None

    def prompt(self, name: str, /, **fields: str) -> str:
        # $field templates, not str.format: prompts are full of literal
        # braces (JSON examples). One trailing newline is the editor's.
        text = (self.home / "prompts" / f"{name}.txt").read_text()
        return Template(text.removesuffix("\n")).substitute(fields)


_loaded: dict = {}


def require_opencode_bin(loaded: Instance | None = None) -> Path:
    """The OpenCode binary, or InstanceError naming both fixes.

    Raises:
        InstanceError: `opencode.bin` is wrong, or nothing resolves.
    """
    found = (loaded or current()).opencode_bin()
    if found is None:
        raise InstanceError(OPENCODE_MISSING)
    return found


def load(home: Path, lenient: bool = False) -> Instance:
    """Load (once per path and mode) the instance at `home`.

    Args:
        lenient: leave out agents with a broken manifest instead of
            refusing (the gate only).
    """
    home = Path(home).resolve()
    key = (home, lenient)
    if key not in _loaded:
        _loaded[key] = Instance(home, lenient)
    return _loaded[key]


def current() -> Instance:
    """The instance behind POINTER.

    Raises:
        InstanceError: pointer missing or broken, or instance incomplete.
    """
    return load(resolve_pointer(POINTER))


def org_record(cwd: Path) -> dict:
    """The instance.json entry of the org that owns `cwd`, {} when none does.

    Reads instance.json and roster.json and nothing else, so it works inside a
    session's box, where the roles and other orgs' manifests are hidden.

    Raises:
        InstanceError: the pointer or either file is missing or unreadable.
    """
    home = resolve_pointer(POINTER)
    try:
        data = json.loads((home / "instance.json").read_text())
        agents = json.loads((home / "roster.json").read_text()).get("agents", {})
    except (OSError, ValueError) as exc:
        raise InstanceError(f"cannot read the instance: {exc}") from exc
    cwd = Path(cwd).resolve()
    org, depth = None, -1
    for agent in agents.values():
        if not agent.get("home"):
            continue
        folder = Path(agent["home"]).expanduser().resolve()
        if (cwd == folder or folder in cwd.parents) and len(folder.parts) > depth:
            org, depth = agent.get("org"), len(folder.parts)
    if org is None:
        root = Path(data.get("repo_root") or "~/repo").expanduser().resolve()
        if root in cwd.parents:
            org = cwd.relative_to(root).parts[0]
    return (data.get("orgs") or {}).get(org) or {}


def current_or_exit() -> Instance:
    try:
        return current()
    except InstanceError as exc:
        logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
        logger.error("%s", exc)
        sys.exit(2)


def check() -> list:
    """Problems with the pointer and the instance's bin symlink, if any."""
    try:
        loaded = current()
    except InstanceError as exc:
        return [str(exc)]
    problems = []
    bin_link = loaded.home / "bin"
    if loaded.home != ENGINE_HOME and not (
        bin_link.is_symlink() and bin_link.resolve() == ENGINE_HOME / "bin"
    ):
        problems.append(
            f"{bin_link} should be a symlink to {engine_dir(loaded.home) / 'bin'}"
        )
    for org, record in loaded.data["orgs"].items():
        if "persona_titles" in (record or {}) and not isinstance(
            record["persona_titles"], bool
        ):
            problems.append(f"orgs.{org}.persona_titles must be true or false")
    return problems


UNION_KEYS = ("toolsets", "skills")
LAST_KEYS = ("allowed_tools", "max_turns", "tier", "harness", "description")
# What recruit.py copies from a manifest into the roster entry.
FROZEN_KEYS = ("toolsets", "skills", "allowed_tools", "max_turns", "tier", "harness")


def provenance(loaded: Instance, agent_id: str) -> list:
    """Each effective setting of an agent with where it came from.

    Returns:
        [(key, value, source)], source being `roster`, `role`, `manifest`
        (a description only) or, for a tool only a toolset brings,
        `toolset`. A union key gives one row per item.

    Raises:
        InstanceError: unknown agent.
    """
    agent = loaded.agent(agent_id)
    raw = _read_json(loaded.home / "roster.json")["agents"].get(agent_id, {})
    role = loaded.catalog[agent["role"]]
    rows = [("role", agent["role"], "roster")]
    for key in UNION_KEYS:
        for item in agent.get(key, []):
            rows.append((key, item, "roster" if item in raw.get(key, []) else "role"))
    for key in LAST_KEYS:
        if key not in agent:
            continue
        if key in raw:
            source = "roster"
        elif key == "description":
            source = "manifest"
        else:
            source = "role"
        if key != "allowed_tools":
            rows.append((key, agent[key], source))
            continue
        base = raw.get(key) or list(role.allowed_tools or ())
        for tool in agent[key]:
            rows.append((key, tool, source if tool in base else "toolset"))
    return rows


def manifest_drift(manifest, raw_entry: dict) -> list:
    """The manifest defaults that differ from the roster entry recruit wrote.

    Returns:
        [(key, manifest value, roster value)]; empty when in step.
    """
    drift = []
    for key in FROZEN_KEYS:
        if key not in manifest.defaults:
            continue
        given, held = manifest.defaults[key], raw_entry.get(key)
        same = (
            sorted(given) == sorted(held or [])
            if isinstance(given, list)
            else given == held
        )
        if not same:
            drift.append((key, given, held))
    if manifest.role_flags != (raw_entry.get("role_flags") or {}):
        drift.append(("role_flags", manifest.role_flags, raw_entry.get("role_flags")))
    return drift


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    if len(argv) == 2 and argv[0] == "show":
        try:
            rows = provenance(current(), argv[1])
        except InstanceError as exc:
            logger.error("%s", exc)
            return 1
        for key, value, source in rows:
            print(f"{key:14} {value}  ({source})")
        return 0
    if argv != ["check"]:
        logger.error("Usage: instance.py check | instance.py show <agent>")
        return 2
    problems = check()
    for problem in problems:
        logger.error("%s", problem)
    if not problems:
        logger.info("Instance OK: %s", current().home)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
