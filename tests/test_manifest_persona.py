# A manifest's persona is the default card (agent-manifest, casts spec): the
# cast card wins, the roster override renames, and with neither the agent
# speaks and looks as its agent.json says.

import json
import shutil
from pathlib import Path

import cast
import instance
import pet_looks as looks
import pytest

EXAMPLE = Path(__file__).resolve().parent.parent / "instance.example"
CARD = """# Penny
The keeper of receipts.

## Lore
x
## Voice
x
## Greets
"Ready."
## Refuses
x
## Reports
x
## Sigil
glyph: P
colour: #112233
"""
PERSONA = {
    "name": "Tally",
    "epithet": "Counts things.",
    "glyph": "T",
    "colour": "#abcdef",
}


@pytest.fixture
def inst(tmp_path: Path) -> Path:
    home = tmp_path / "instance"
    shutil.copytree(EXAMPLE, home)
    return home


def setup(inst: Path, tmp_path: Path, cast_cards: dict | None, card=PERSONA, **extra):
    data = json.loads((inst / "instance.json").read_text())
    if cast_cards is None:
        data.pop("cast", None)
    else:
        folder = tmp_path / "cast"
        folder.mkdir()
        for role, text in cast_cards.items():
            (folder / f"{role}.md").write_text(text)
        data["cast"] = str(folder)
    (inst / "instance.json").write_text(json.dumps(data))
    repo = tmp_path / "repos/tally"
    repo.mkdir(parents=True)
    (repo / "ROLE.md").write_text("# Role\n")
    manifest = {"schema": 1, "name": "tally", "role_md": "ROLE.md"}
    if card:
        manifest["persona"] = card
    (repo / "agent.json").write_text(json.dumps(manifest))
    roster = json.loads((inst / "roster.json").read_text())
    roster["agents"]["tally@personal"] = {
        "home": str(repo), "org": "personal", "description": "x", "role": "tally", **extra,
    }  # fmt: skip
    (inst / "roster.json").write_text(json.dumps(roster))
    return instance.load(inst)


def test_no_cast_uses_the_manifest_persona(inst, tmp_path):
    loaded = setup(inst, tmp_path, None)
    text = cast.persona_for(loaded, "tally@personal")
    assert text.startswith("# Tally\n\nCounts things.")
    assert "glyph" not in text


def test_cast_without_a_card_uses_the_manifest_persona(inst, tmp_path):
    loaded = setup(inst, tmp_path, {})
    assert cast.persona_for(loaded, "tally@personal").startswith("# Tally")


def test_cast_card_wins(inst, tmp_path):
    loaded = setup(inst, tmp_path, {"tally": CARD})
    assert cast.persona_for(loaded, "tally@personal").startswith("# Penny")


def test_roster_override_renames_the_manifest_card(inst, tmp_path):
    loaded = setup(inst, tmp_path, None, persona="Abacus")
    assert cast.persona_for(loaded, "tally@personal").startswith("# Abacus")


def test_no_persona_anywhere_runs_without_one(inst, tmp_path):
    loaded = setup(inst, tmp_path, {}, card=None)
    assert cast.persona_for(loaded, "tally@personal") is None
    assert "tally" not in looks.cast_looks(loaded)


def test_pets_look_falls_back_to_the_manifest(inst, tmp_path):
    loaded = setup(inst, tmp_path, None)
    got = looks.cast_looks(loaded)["tally"]
    assert (got["name"], got["glyph"], got["colour"], got["greet"]) == (
        "Tally", "T", "#abcdef", None,
    )  # fmt: skip


def test_pets_look_from_the_cast_card_wins(inst, tmp_path):
    loaded = setup(inst, tmp_path, {"tally": CARD})
    assert looks.cast_looks(loaded)["tally"]["glyph"] == "P"
