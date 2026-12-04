import json
from pathlib import Path

import cast
import instance
import pytest

CARD = """# Warden
The one at the door.

## Lore
Warden keeps the door. Warden has seen every trick.

## Voice
Short. Flat. Never says "probably".

## Greets
"State your business."

## Refuses
"Not through this door."

## Reports
Verdict first, then the reason.

## Sigil
glyph: ⛨
colour: #445566
"""


def write_card(cast_dir: Path, role: str, text: str = CARD) -> None:
    cast_dir.mkdir(parents=True, exist_ok=True)
    (cast_dir / f"{role}.md").write_text(text)


@pytest.fixture
def inst(tmp_path):
    # Minimal instance: cast path and roster are what cast.py reads.
    home = tmp_path / "inst"
    home.mkdir()
    cast_dir = tmp_path / "casts/office"
    write_card(cast_dir, "gate")
    data = {
        "operator": {"name": "Operator", "timezone": "UTC"},
        "orgs": {},
        "orchestrator": {"id": "chief@personal", "display": "Chief"},
        "unit_prefix": "retinue-job",
        "services": {},
        "cast": str(cast_dir),
    }
    (home / "instance.json").write_text(json.dumps(data))
    roster = {
        "agents": {
            "warden@personal": {"role": "gate", "home": str(tmp_path / "w")},
            "keeper@acme": {
                "role": "gate", "home": str(tmp_path / "k"), "persona": "Keeper",
            },
            "app@acme": {"role": "developer", "home": str(tmp_path / "app")},
        }
    }  # fmt: skip
    (home / "roster.json").write_text(json.dumps(roster))
    return instance.Instance(home)


# --[ card parsing ]----------------------------------------------------------


def test_card_parses_name_epithet_and_sections(tmp_path):
    write_card(tmp_path, "gate")
    card = cast.load_card(tmp_path, "gate")
    assert card.name == "Warden"
    assert card.epithet == "The one at the door."
    assert set(cast.REQUIRED_SECTIONS) <= set(card.sections)


def test_card_missing_a_section_names_cast_role_and_section(tmp_path):
    write_card(tmp_path / "office", "gate", CARD.replace("## Refuses", "## Other"))
    with pytest.raises(cast.CastError, match=r"office.*gate.*Refuses"):
        cast.load_card(tmp_path / "office", "gate")


def test_card_without_a_title_is_rejected(tmp_path):
    write_card(tmp_path, "gate", CARD.replace("# Warden\n", ""))
    with pytest.raises(cast.CastError, match="title"):
        cast.load_card(tmp_path, "gate")


def test_missing_card_is_a_cast_error(tmp_path):
    with pytest.raises(cast.CastError, match="gate"):
        cast.load_card(tmp_path, "gate")


def test_injected_text_drops_the_sigil(tmp_path):
    write_card(tmp_path, "gate")
    text = cast.load_card(tmp_path, "gate").injected()
    assert "## Reports" in text
    assert "Sigil" not in text and "#445566" not in text


# --[ persona resolution ]----------------------------------------------------


def test_persona_uses_the_card_name_without_an_override(inst):
    text = cast.persona_for(inst, "warden@personal")
    assert text.startswith("# Warden")


def test_roster_persona_overrides_the_card_name_everywhere(inst):
    text = cast.persona_for(inst, "keeper@acme")
    assert text.startswith("# Keeper")
    assert "Keeper keeps the door" in text
    assert "Warden" not in text


def test_developer_agents_get_no_persona(inst):
    assert cast.persona_for(inst, "app@acme") is None


def test_no_cast_key_means_no_persona(inst):
    del inst.data["cast"]
    assert cast.persona_for(inst, "warden@personal") is None


# --[ sigil ]-----------------------------------------------------------------


def test_sigil_gives_glyph_colour_and_no_arrival_by_default(tmp_path):
    write_card(tmp_path, "gate")
    assert cast.load_card(tmp_path, "gate").sigil() == {
        "glyph": "⛨",
        "colour": "#445566",
        "arrive": None,
    }


def test_sigil_reads_an_arrival_effect(tmp_path):
    text = CARD.replace("colour: #445566", "colour: #445566\narrive: from-shadow")
    write_card(tmp_path, "gate", text)
    assert cast.load_card(tmp_path, "gate").sigil()["arrive"] == "from-shadow"


def test_bad_colour_is_dropped_not_trusted(tmp_path):
    write_card(tmp_path, "gate", CARD.replace("#445566", "red; background:url(x)"))
    assert cast.load_card(tmp_path, "gate").sigil()["colour"] is None


# --[ session label ]---------------------------------------------------------


def opt_in(inst, org: str, value=True) -> None:
    inst.data["orgs"][org] = {"persona_titles": value}


def test_session_label_puts_the_card_name_before_the_agent_id(inst):
    opt_in(inst, "personal")
    assert cast.session_label(inst, "warden@personal") == "Warden@personal"


def test_session_label_prefers_the_roster_persona_override(inst):
    opt_in(inst, "acme")
    assert cast.session_label(inst, "keeper@acme") == "Keeper@acme"


def test_session_label_is_the_roster_id_in_an_org_that_has_not_opted_in(inst):
    # The default is off: a new company org shows the roster id (casts spec).
    assert cast.session_label(inst, "warden@personal") == "warden@personal"
    assert cast.session_label(inst, "keeper@acme") == "keeper@acme"


def test_session_label_is_the_roster_id_when_the_org_opts_out(inst):
    opt_in(inst, "personal", value=False)
    assert cast.session_label(inst, "warden@personal") == "warden@personal"


def test_persona_titles_is_true_only_for_an_org_that_says_so(inst):
    opt_in(inst, "personal")
    assert inst.persona_titles("personal") is True
    assert inst.persona_titles("acme") is False
    assert inst.persona_titles("nobody") is False


def test_session_label_is_the_bare_id_for_a_developer(inst):
    assert cast.session_label(inst, "app@acme") == "app@acme"


def test_session_label_is_the_bare_id_for_an_agent_not_in_the_roster(inst):
    assert cast.session_label(inst, "repo@acme") == "repo@acme"


def test_session_label_is_the_bare_id_without_a_cast(inst):
    del inst.data["cast"]
    assert cast.session_label(inst, "warden@personal") == "warden@personal"


def test_session_label_survives_a_broken_card(inst):
    opt_in(inst, "personal")
    (cast.cast_dir(inst) / "gate.md").write_text("not a card")
    assert cast.session_label(inst, "warden@personal") == "warden@personal"
