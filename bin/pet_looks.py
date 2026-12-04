# ----------------------------------------------------------------------------
#  FILE     pet_looks.py
#  PURPOSE  How a retinue agent's pet looks and what it is called: role
#           colours, cast cards, manifest personas and labels.
#  PART OF  retinue
#  CREATED  2026-11-30
# ----------------------------------------------------------------------------
#  WHY      The pets pulse knows no roster or cast (pets-standalone): retinue
#           resolves each agent's label and look here and hands them over in
#           the annotations file (`annotate.py`).
#  READ     Cast cards (`cast.load_card`): the name, sigil and the first
#           line of `Greets`. The greeting is the cast's own stock line,
#           never an agent's words.
#  GOTCHA   A developer (dev-task role) pet shows its repo's folder name
#           only: the org stays off the screen.
# ----------------------------------------------------------------------------
"""Pet looks and labels."""

from pathlib import Path

# The arrival effects the pets stream contract knows (retinue-pets, contract/).
ARRIVALS = ("fade", "from-shadow", "walk-in-east")

ROLE_COLOURS = {
    "orchestrator": "#c9a227", "gate": "#8b1e1e", "planner": "#1f6f8b",
    "admin": "#b5651d", "docs": "#2f4f6f", "swarm": "#4a5d23",
    "doctor": "#3a7d44",
}  # fmt: skip
WORKER_COLOUR = "#808080"
DEFAULT_COLOUR = "#5a5a5a"


def arrival(effect: str | None) -> str:
    return effect if effect in ARRIVALS else "fade"


def look_for(agent: dict, looks: dict, catalog: dict) -> dict:
    role = agent.get("role")
    if catalog[role].devtask:
        return {"colour": WORKER_COLOUR, "glyph": None, "arrive": "fade", "greet": None}
    cast_look = looks.get(role)
    if cast_look:
        return {
            "colour": cast_look.get("colour") or ROLE_COLOURS.get(role, DEFAULT_COLOUR),
            "glyph": cast_look.get("glyph"),
            "arrive": arrival(cast_look.get("arrive")),
            "greet": cast_look.get("greet"),
        }
    colour = ROLE_COLOURS.get(role, DEFAULT_COLOUR)
    return {"colour": colour, "glyph": None, "arrive": "fade", "greet": None}


def worker_look(catalog: dict) -> dict:
    """The neutral look of a session no roster agent owns."""
    return look_for({"role": "developer"}, {}, catalog)


def label_for(agent: dict, looks: dict, catalog: dict) -> str:
    role = agent.get("role", "")
    if catalog[role].devtask:
        # Repo name only: the org stays off the screen.
        return Path(agent["home"]).name
    if role in looks:
        return agent.get("persona") or looks[role].get("name") or role
    return role


def cast_looks(loaded) -> dict:
    import cast  # imports instance only

    folder = cast.cast_dir(loaded)
    looks = {}
    for role, role_def in loaded.catalog.items():
        if folder is None or not role_def.persona:
            continue
        try:
            card = cast.load_card(folder, role)
        except cast.CastError:
            continue
        # The card's own stock line: written by the cast, never by an agent.
        greet = card.sections["Greets"].splitlines()[0].strip().strip('"')
        looks[role] = {"name": card.name, "greet": greet, **card.sigil()}
    return {**manifest_looks(loaded, set(looks)), **looks}


def manifest_looks(loaded, taken: set) -> dict:
    """Looks from agent.json personas, for roles the cast gives no card.

    Looks are keyed by role, so a manifest's look is used only when its
    agent is the role's sole holder: never painted onto another agent. No
    greeting: a stock line is the cast's to write, never an agent's.
    """
    import cast

    holders: dict = {}
    for agent_id, agent in loaded.roster["agents"].items():
        holders.setdefault(agent.get("role"), []).append(agent_id)
    looks = {}
    for agent_id in getattr(loaded, "manifests", {}):
        role = loaded.roster["agents"].get(agent_id, {}).get("role")
        if role in taken or holders.get(role) != [agent_id]:
            continue
        role_def = loaded.catalog.get(role)
        if role_def is None or not role_def.persona:
            continue
        card = cast.manifest_card(loaded, agent_id)
        if card is not None:
            looks[role] = {"name": card.name, "greet": None, **card.sigil()}
    return looks
