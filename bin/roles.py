# ----------------------------------------------------------------------------
#  FILE     roles.py
#  PURPOSE  Load the role catalog: the instance's roles, then the engine's.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      Roles are data. Scripts ask a role for its flags and defaults
#           instead of comparing role names, so a custom role works without
#           engine edits.
#  READ     Pure: no instance, no pointer. instance.py is the only caller
#           that passes real directories. Lookup order and overrides follow
#           pick(), shared with skills. Packs are retired (dissolve-packs):
#           an agent repo carries its own role through its agent.json.
# ----------------------------------------------------------------------------

import json
from dataclasses import dataclass
from pathlib import Path

MANIFEST = "role.json"
ROLE_TEXT = "role.md"
TEMPLATE_DIR = "template"

# Keys a manifest may hold. Anything else is a typo until proven otherwise.
FLAG_KEYS = ("persona", "devtask", "always_on", "template")
DEFAULT_KEYS = ("toolsets", "skills", "allowed_tools", "max_turns")
KNOWN_KEYS = frozenset(FLAG_KEYS + DEFAULT_KEYS)


class RoleError(Exception):
    """A role folder is missing, malformed, or clashes with another source."""


@dataclass(frozen=True)
class Role:
    """One catalog role. Flags default to off; defaults to empty."""

    name: str
    source: str  # "instance", "agent:<name>" or "engine"
    folder: Path
    persona: bool = False
    devtask: bool = False
    always_on: bool = False
    toolsets: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] | None = None
    max_turns: int | None = None
    role_md: Path | None = None
    template: Path | None = None


def _read_manifest(folder: Path) -> dict:
    manifest = folder / MANIFEST
    if not manifest.is_file():
        raise RoleError(f"Role {folder.name!r} has no {MANIFEST} in {folder}")
    try:
        data = json.loads(manifest.read_text())
    except ValueError as exc:
        raise RoleError(f"{manifest} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RoleError(f"{manifest} must hold a JSON object")
    unknown = sorted(set(data) - KNOWN_KEYS)
    if unknown:
        raise RoleError(f"{manifest} has unknown keys: {', '.join(unknown)}")
    return data


def _scan(base: Path, source: str) -> dict[str, Role]:
    roles_dir = base / "roles"
    if not roles_dir.is_dir():
        return {}
    found: dict[str, Role] = {}
    for folder in sorted(p for p in roles_dir.iterdir() if p.is_dir()):
        found[folder.name] = _build(folder, source, _read_manifest(folder))
    return found


def _build(folder: Path, source: str, data: dict) -> Role:
    template = folder / TEMPLATE_DIR
    if data.get("template") and not template.is_dir():
        raise RoleError(
            f"Role {folder.name!r} declares a template but {template} is missing"
        )
    role_md = folder / ROLE_TEXT
    allowed = data.get("allowed_tools")
    return Role(
        name=folder.name,
        source=source,
        folder=folder,
        persona=bool(data.get("persona", False)),
        devtask=bool(data.get("devtask", False)),
        always_on=bool(data.get("always_on", False)),
        toolsets=tuple(data.get("toolsets", ())),
        skills=tuple(data.get("skills", ())),
        allowed_tools=tuple(allowed) if allowed is not None else None,
        max_turns=data.get("max_turns"),
        role_md=role_md if role_md.is_file() else None,
        template=template if data.get("template") else None,
    )


AGENT_SOURCE = "agent:"


# --[ lookup order ]-----------------------------------------------------------
#
# One rule for roles and skills: the instance, then the engine. A name both
# offer needs a declared override (`role:<n>`, `skill:<n>` in instance.json
# `overrides`), so a shadow is never an accident.


def offered(folder: Path, kind: str, marker: str) -> tuple[str, ...]:
    """Names under `folder/kind` whose folder holds `marker`: a role or skill."""
    base = Path(folder) / kind
    if not base.is_dir():
        return ()
    return tuple(
        sorted(p.name for p in base.iterdir() if p.is_dir() and (p / marker).exists())
    )


def pick(kind: str, offers: list, overrides) -> dict:
    """Resolve names over sources given in lookup order.

    Args:
        kind: `role` or `skill`, as in an override entry.
        offers: (source, {name: thing}) pairs, first source first.
        overrides: entries like `role:planner` the instance declared.

    Returns:
        {name: (source, thing)} with the winning source for each name.

    Raises:
        RoleError: a name offered twice without a declared override.
    """
    by_name: dict[str, list] = {}
    for source, things in offers:
        for name, thing in things.items():
            by_name.setdefault(name, []).append((source, thing))
    chosen = {}
    for name, found in by_name.items():
        if len(found) > 1 and f"{kind}:{name}" not in overrides:
            sources = [source for source, _ in found]
            raise RoleError(
                f"The {kind} {name!r} is offered by {' and '.join(sources)}; "
                f"add {kind}:{name} to instance.json overrides to use "
                f"the {sources[0]} copy, or remove one"
            )
        chosen[name] = found[0]
    return chosen


AGENT_FLAGS = ("persona", "devtask", "always_on")


def agent_role(manifest, catalog: dict, flags: dict | None = None) -> Role:
    """The role an agent repo carries in its own `role_md`, for that agent.

    Named after the manifest's `name`; it never shadows a catalog role.
    Its flags are `flags`, the roster's copy of the manifest's `role_flags`
    (frozen at recruit: an agent edits its own repo, so a live `devtask`
    would let it make itself a developer). A flag the copy leaves out is
    off, except `persona`, on when the manifest gives a persona.

    Raises:
        RoleError: the name is already a catalog role, or `flags` is not
            an object of true/false for known flags.
    """
    if manifest.name in catalog:
        raise RoleError(
            f"{manifest.path}: role text named {manifest.name!r} would shadow "
            f"the catalog role {manifest.name!r}; rename it or use `role`"
        )
    flags = {} if flags is None else flags
    if not isinstance(flags, dict) or any(
        key not in AGENT_FLAGS or not isinstance(value, bool)
        for key, value in flags.items()
    ):
        raise RoleError(
            f"roster role_flags must map {', '.join(AGENT_FLAGS)} to true or "
            "false; recruit again to copy them from the manifest"
        )
    return Role(
        name=manifest.name,
        source=AGENT_SOURCE + manifest.name,
        folder=manifest.repo,
        persona=flags.get("persona", bool(manifest.persona)),
        devtask=flags.get("devtask", False),
        always_on=flags.get("always_on", False),
        role_md=manifest.role_md,
    )


def load_catalog(
    engine_dir: Path,
    instance_dir: Path,
    overrides: tuple | list = (),
) -> dict[str, Role]:
    """Return every role by name, resolved instance, then engine.

    Args:
        engine_dir: the engine checkout.
        instance_dir: the instance repo (may lack `roles/`).
        overrides: declared `role:<name>` entries; others are ignored here.

    Raises:
        RoleError: a manifest is missing, malformed or has unknown keys, a
            declared template is absent, or a name is offered twice without
            an override.
    """
    offers = [
        ("instance", _scan(Path(instance_dir), "instance")),
        ("engine", _scan(Path(engine_dir), "engine")),
    ]
    chosen = pick("role", offers, overrides)
    # Engine names first, then the instance's: the order callers have always
    # seen, so nothing that lists roles reorders.
    order = [name for _, things in reversed(offers) for name in things]
    return {name: chosen[name][1] for name in dict.fromkeys(order)}
