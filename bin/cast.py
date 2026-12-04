# ----------------------------------------------------------------------------
#  FILE     cast.py
#  PURPOSE  Read persona cards from the instance's chosen cast.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  WHY      A persona is data: one card per role in a cast repo, picked by
#           the instance. Nothing about a persona lives in an agent's repo.
#  READ     Card shape is fixed (casts spec): `# Name`, an epithet line,
#           then the REQUIRED_SECTIONS. The cast repo is neither engine nor
#           instance; the instance only names its path.
#  GOTCHA   Imported by the SessionStart hook, which runs on system
#           python3 (3.10): stdlib only.
# ----------------------------------------------------------------------------

import re
from dataclasses import dataclass
from pathlib import Path

import instance

REQUIRED_SECTIONS = ("Lore", "Voice", "Greets", "Refuses", "Reports", "Sigil")
# Sigil and colour are for the pets widgets later; the model gets nothing
# from a glyph, so it never sees them.
NOT_INJECTED = ("Sigil",)
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


class CastError(Exception):
    """A cast or card is missing or malformed."""


@dataclass(frozen=True)
class Card:
    name: str
    epithet: str
    sections: dict

    def injected(self) -> str:
        """The card as the model reads it: title, epithet, sections, no sigil."""
        parts = [f"# {self.name}", *([self.epithet] if self.epithet else [])]
        for title, body in self.sections.items():
            if title not in NOT_INJECTED:
                parts.append(f"## {title}\n{body}")
        return "\n\n".join(parts)

    def renamed(self, name: str) -> "Card":
        """The same card speaking under another name, lore included."""
        # A plain word swap: right for a rename of the same figure, wrong for
        # a different one, whose name would inherit this card's whole story.
        # A different figure needs its own card (casts spec).
        pattern = re.compile(rf"\b{re.escape(self.name)}\b")

        def swap(text: str) -> str:
            return pattern.sub(name, text)

        sections = {title: swap(body) for title, body in self.sections.items()}
        return Card(name=name, epithet=swap(self.epithet), sections=sections)

    def sigil(self) -> dict:
        """The pets' look: glyph, `#rrggbb` colour, optional arrival effect."""
        fields = {}
        for line in self.sections.get("Sigil", "").splitlines():
            key, _, value = line.partition(":")
            fields[key.strip().lower()] = value.strip()
        colour = fields.get("colour", "")
        # The overlay paints with it: anything but a plain hex colour is
        # dropped, never passed on into a style.
        return {
            "glyph": fields.get("glyph") or None,
            "colour": colour if HEX_COLOUR.fullmatch(colour) else None,
            "arrive": fields.get("arrive") or None,
        }


# --[ 1. parsing ]------------------------------------------------------------


def load_card(cast_dir: Path, role: str) -> Card:
    """Parse `<cast_dir>/<role>.md`.

    Raises:
        CastError: the file is missing, has no `# Name` title, or lacks a
            required section. The message names the cast and the role.
    """
    where = f"cast {cast_dir.name}, role {role}"
    path = cast_dir / f"{role}.md"
    try:
        lines = path.read_text().splitlines()
    except OSError as exc:
        raise CastError(f"{where}: cannot read {path}: {exc}") from exc

    content = [line for line in lines if line.strip()]
    if not content or not content[0].startswith("# "):
        raise CastError(f"{where}: card has no `# Name` title")
    name = content[0][2:].strip()
    # The epithet is the first plain line after the title, by contract.
    epithet = content[1].strip() if len(content) > 1 else ""
    if epithet.startswith("#"):
        epithet = ""

    sections: dict = {}
    current = None
    for line in lines:
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    sections = {title: "\n".join(body).strip() for title, body in sections.items()}

    missing = [title for title in REQUIRED_SECTIONS if title not in sections]
    if missing:
        raise CastError(f"{where}: card lacks section(s): {', '.join(missing)}")
    return Card(name=name, epithet=epithet, sections=sections)


# --[ 2. resolution ]---------------------------------------------------------
#
# The instance picks the cast; the roster's `persona` renames one agent.
# No `cast` key is a valid setup (a bare engine install): no persona at all.


def cast_dir(loaded: instance.Instance) -> Path | None:
    """The instance's cast folder, or None when it names no cast."""
    path = loaded.data.get("cast")
    return Path(path).expanduser() if path else None


def manifest_card(loaded: instance.Instance, agent_id: str) -> Card | None:
    """The default card an agent's `agent.json` persona gives, if any.

    Name and epithet only, plus a Sigil for the pets: a manifest changes
    voice and look, never tools, scope or approvals (casts spec).
    """
    found = getattr(loaded, "manifests", {}).get(agent_id)
    persona = found.persona if found is not None else {}
    if not persona.get("name"):
        return None
    sigil = "\n".join(
        f"{key}: {persona[key]}" for key in ("glyph", "colour") if persona.get(key)
    )
    return Card(
        name=persona["name"],
        epithet=persona.get("epithet", ""),
        sections={"Sigil": sigil} if sigil else {},
    )


def card_for(loaded: instance.Instance, agent_id: str) -> Card | None:
    """The agent's card: the cast's, else its manifest's, else None.

    Raises:
        CastError: the cast has no usable card and the manifest gives none.
    """
    agent = loaded.agent(agent_id)
    if not loaded.role_flag(agent, "persona"):
        return None
    folder = cast_dir(loaded)
    if folder is None:
        return manifest_card(loaded, agent_id)
    try:
        return load_card(folder, agent["role"])
    except CastError:
        card = manifest_card(loaded, agent_id)
        if card is None:
            raise
        return card


def persona_for(loaded: instance.Instance, agent_id: str) -> str | None:
    """The card text to inject for `agent_id`, or None for no persona.

    The cast card wins, then the roster's persona override renames it; with
    no cast card the manifest's persona is the default.

    Raises:
        CastError: a cast is set, the agent's card can't be loaded and its
            manifest gives no persona.
    """
    agent = loaded.agent(agent_id)
    card = card_for(loaded, agent_id)
    if card is None:
        return None
    override = agent.get("persona")
    if override and override != card.name:
        card = card.renamed(override)
    return card.injected()


def session_label(loaded: instance.Instance, agent_id: str) -> str:
    """`<Persona>@<org>` for the session list, or the bare agent id.

    Only an org that set `persona_titles: true` leads with the persona; in any
    other org the title shows the roster id (casts spec). Desktop and phone
    truncate the end of a name, so the persona leads where it is allowed. A
    missing cast, a developer, an unlisted id or a broken card all fall back
    to the id: a name must never stop a session from opening.
    """
    org = agent_id.partition("@")[2]
    if not org or not loaded.persona_titles(org):
        return agent_id
    try:
        agent = loaded.agent(agent_id)
        card = card_for(loaded, agent_id)
        if card is None:
            return agent_id
        name = agent.get("persona") or card.name
    except (instance.InstanceError, CastError):
        return agent_id
    return f"{name}@{org}"
