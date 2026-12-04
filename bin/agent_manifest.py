# ----------------------------------------------------------------------------
#  FILE     agent_manifest.py
#  PURPOSE  Load and check `agent.json`: what an agent repo says about itself.
#  PART OF  retinue
#  CREATED  2026-11-27
# ----------------------------------------------------------------------------
#  WHY      An agent repo that works alone carries its own role, defaults,
#           needs and default persona, so the roster keeps only what is the
#           operator's: home, org, providers, trust, scope.
#  READ     Pure: no instance, no pointer. instance.py merges the result
#           (role, then manifest, then roster). Trust never travels: keys
#           only the operator may set are refused here, by name.
#  GOTCHA   Imported by the gate hooks through instance.py, which run on
#           system python3 (3.10): stdlib only.
# ----------------------------------------------------------------------------

import json
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

FILENAME = "agent.json"
SCHEMA = 1

TOP_KEYS = frozenset((
    "schema", "name", "role", "role_md", "role_flags", "description",
    "defaults", "requires", "owns", "gated_scripts", "persona",
))  # fmt: skip
DEFAULT_KEYS = frozenset((
    "toolsets", "skills", "allowed_tools", "max_turns", "tier", "harness",
))  # fmt: skip
REQUIRE_KEYS = frozenset(("clis", "mcp", "python"))
PERSONA_KEYS = frozenset(("name", "epithet", "glyph", "colour"))
# A `role_md` role's flags, as a catalog role.json has them. Only with
# `role_md`: a catalog role's flags are the catalog's.
ROLE_FLAG_KEYS = frozenset(("persona", "devtask", "always_on"))
# Keys that belong to the operator, never to a repo someone else may share.
OPERATOR_KEYS = frozenset((
    "home", "org", "provider", "providers", "trusted_mcp", "phone", "reads",
    "writes", "grants", "delegable", "runner",
))  # fmt: skip
TIERS = ("smart", "standard", "fast")


class ManifestError(Exception):
    """An `agent.json` is unreadable, malformed, or claims an operator key."""


@dataclass(frozen=True)
class Manifest:
    """One agent repo's `agent.json`, checked."""

    path: Path
    name: str
    role: str | None = None
    role_md: Path | None = None
    role_flags: dict = field(default_factory=dict)
    description: str | None = None
    defaults: dict = field(default_factory=dict)
    requires: dict = field(default_factory=dict)
    owns: tuple = ()
    gated_scripts: dict = field(default_factory=dict)
    persona: dict = field(default_factory=dict)

    @property
    def repo(self) -> Path:
        return self.path.parent


def _fail(path: Path, message: str) -> ManifestError:
    return ManifestError(f"{path}: {message}")


def _strings(path: Path, where: str, value) -> tuple:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _fail(path, f"{where} must be a list of strings")
    return tuple(value)


def _inside(path: Path, where: str, value: str) -> PurePosixPath:
    # A repo path: relative, no `..`, so a shared manifest names only its own
    # files.
    rel = PurePosixPath(value)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise _fail(path, f"{where} {value!r} is not a path inside the repo")
    return rel


def _section(path: Path, data: dict, key: str, known: frozenset) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise _fail(path, f"`{key}` must be an object")
    claimed = sorted(set(value) & OPERATOR_KEYS)
    if claimed:
        raise _fail(path, f"`{key}.{claimed[0]}` is the operator's, set only in "
                          "the roster")  # fmt: skip
    unknown = sorted(set(value) - known)
    if unknown:
        raise _fail(path, f"unknown key `{key}.{unknown[0]}`")
    return value


def _defaults(path: Path, data: dict) -> dict:
    value = _section(path, data, "defaults", DEFAULT_KEYS)
    out: dict = {}
    for key in ("toolsets", "skills", "allowed_tools"):
        if key in value:
            out[key] = list(_strings(path, f"defaults.{key}", value[key]))
    if "max_turns" in value:
        turns = value["max_turns"]
        if not isinstance(turns, int) or isinstance(turns, bool) or turns < 1:
            raise _fail(path, "defaults.max_turns must be a positive integer")
        out["max_turns"] = turns
    if "tier" in value:
        if value["tier"] not in TIERS:
            raise _fail(path, f"defaults.tier must be one of {', '.join(TIERS)}")
        out["tier"] = value["tier"]
    if "harness" in value:
        if not isinstance(value["harness"], str):
            raise _fail(path, "defaults.harness must be a string")
        out["harness"] = value["harness"]
    return out


def _requires(path: Path, data: dict) -> dict:
    value = _section(path, data, "requires", REQUIRE_KEYS)
    out: dict = {}
    for key in ("clis", "mcp"):
        if key in value:
            out[key] = _strings(path, f"requires.{key}", value[key])
    if "python" in value:
        if not isinstance(value["python"], str):
            raise _fail(path, "requires.python must be a path")
        out["python"] = str(_inside(path, "requires.python", value["python"]))
    return out


def _gated(path: Path, repo: Path, data: dict) -> dict:
    value = data.get("gated_scripts", {})
    if not isinstance(value, dict):
        raise _fail(path, "`gated_scripts` must map a script path to its free "
                          "subcommands")  # fmt: skip
    out: dict = {}
    for script, free in value.items():
        rel = _inside(path, "gated_scripts", script)
        if not (repo / rel).is_file():
            raise _fail(path, f"gated_scripts {script!r} is not a file inside "
                              "the repo")  # fmt: skip
        out[str(rel)] = frozenset(_strings(path, f"gated_scripts.{script}", free))
    return out


def _persona(path: Path, data: dict) -> dict:
    value = _section(path, data, "persona", PERSONA_KEYS)
    for key, text in value.items():
        if not isinstance(text, str) or not text.strip():
            raise _fail(path, f"persona.{key} must be a non-empty string")
    if value and "name" not in value:
        raise _fail(path, "persona needs a `name`")
    return dict(value)


def _role_flags(path: Path, data: dict) -> dict:
    value = _section(path, data, "role_flags", ROLE_FLAG_KEYS)
    if value and data.get("role_md") is None:
        raise _fail(path, "`role_flags` needs `role_md`: a catalog role's "
                          "flags are the catalog's")  # fmt: skip
    for key, flag in value.items():
        if not isinstance(flag, bool):
            raise _fail(path, f"role_flags.{key} must be true or false")
    return dict(value)


def parse(path: Path, data) -> Manifest:
    """Check one manifest's content.

    Raises:
        ManifestError: naming the file and the first problem found.
    """
    if not isinstance(data, dict):
        raise _fail(path, "must hold a JSON object")
    claimed = sorted(set(data) & OPERATOR_KEYS)
    if claimed:
        raise _fail(path, f"`{claimed[0]}` is the operator's, set only in the "
                          "roster")  # fmt: skip
    unknown = sorted(set(data) - TOP_KEYS)
    if unknown:
        raise _fail(path, f"unknown key `{unknown[0]}`")
    if data.get("schema") != SCHEMA:
        raise _fail(path, f"`schema` must be {SCHEMA}")
    name = data.get("name")
    if not isinstance(name, str) or not name or "/" in name or "@" in name:
        raise _fail(path, "`name` must be a plain name, the repo part of an id")
    role, role_md = data.get("role"), data.get("role_md")
    if role is None and role_md is None:
        raise _fail(path, "one of `role` or `role_md` is required")
    if role is not None and role_md is not None:
        raise _fail(path, "give `role` or `role_md`, not both")
    if role is not None and (not isinstance(role, str) or not role):
        raise _fail(path, "`role` must be a role name")
    repo = path.parent
    md_path = None
    if role_md is not None:
        if not isinstance(role_md, str):
            raise _fail(path, "`role_md` must be a path")
        md_path = repo / _inside(path, "role_md", role_md)
        if not md_path.is_file():
            raise _fail(path, f"role_md {role_md!r} does not exist")
    description = data.get("description")
    if description is not None and not isinstance(description, str):
        raise _fail(path, "`description` must be a string")
    owns = tuple(
        str(_inside(path, "owns", item))
        for item in _strings(path, "owns", data.get("owns", []))
    )
    return Manifest(
        path=path,
        name=name,
        role=role,
        role_md=md_path,
        role_flags=_role_flags(path, data),
        description=description,
        defaults=_defaults(path, data),
        requires=_requires(path, data),
        owns=owns,
        gated_scripts=_gated(path, repo, data),
        persona=_persona(path, data),
    )


def load(repo: Path) -> Manifest | None:
    """The repo's manifest, or None when it has no `agent.json`.

    Raises:
        ManifestError: the file exists but is not valid JSON or fails a check.
    """
    path = Path(repo) / FILENAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise _fail(path, f"is not valid JSON: {exc}") from exc
    return parse(path, data)


def _roster_copy(value) -> dict | None:
    # The roster's frozen copy, as recruit.py wrote it; None if malformed.
    if not isinstance(value, dict):
        return None
    out = {}
    for path, free in value.items():
        if not isinstance(path, str) or not isinstance(free, list):
            return None
        out[path] = frozenset(f for f in free if isinstance(f, str))
    return out


def gated_union(frozen: dict | None, live: dict | None) -> dict:
    """The roster copy and the live manifest, restrict-only.

    A script is gated if either names it; a subcommand is free only if every
    side that names the script lists it as free.
    """
    out: dict = {}
    for side in (frozen or {}, live or {}):
        for path, free in side.items():
            out[path] = out[path] & free if path in out else frozenset(free)
    return out


def gate_table(roster_path: Path) -> list:
    """Each agent home's gated scripts, read so that nothing raises.

    Returns:
        (home, gated) pairs, `gated` being {path in home: free subcommands}
        or a string naming why the home is unreadable; the gate then gates
        every script call into it. Homes with nothing gated are left out.
    """
    try:
        agents = json.loads(Path(roster_path).read_text()).get("agents") or {}
        items = list(agents.items())
    except Exception:  # noqa: BLE001 - the instance's own reader reports this
        return []
    table = []
    for agent_id, agent in items:
        if not isinstance(agent, dict) or not isinstance(agent.get("home"), str):
            continue
        if not agent["home"]:
            continue
        try:
            home = Path(agent["home"]).expanduser()
        except Exception:  # noqa: BLE001, S112 - e.g. an unknown ~user
            continue
        frozen = _roster_copy(agent.get("gated_scripts", {}))
        if frozen is None:
            table.append((home, f"{agent_id}'s roster gated_scripts is malformed"))
            continue
        try:
            manifest = load(home)
            live = manifest.gated_scripts if manifest is not None else {}
        except Exception as exc:  # noqa: BLE001 - one bad home must not disable the gate
            if frozen:
                live = {}
            else:
                table.append((home, f"{agent_id}'s {FILENAME} is unreadable: {exc}"))
                continue
        gated = gated_union(frozen, live)
        if gated:
            table.append((home, gated))
    return table
