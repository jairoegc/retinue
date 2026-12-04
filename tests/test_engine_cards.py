"""The engine's orchestrator instructions name cards that ship with it.

Cards are named as `bin/cards/<name>.md`, which resolves from any instance
home because the instance's `bin` links to the engine's.
"""

from pathlib import Path

import agents_md

ENGINE = Path(__file__).resolve().parent.parent


def test_every_card_the_engine_names_exists():
    text = (ENGINE / "CLAUDE.md").read_text(encoding="utf-8")
    named = agents_md.named_cards(text)
    assert named, "the engine names no cards"
    for path in named:
        assert path.startswith("bin/cards/"), path
    assert agents_md.missing_cards(text, ENGINE) == []


def test_every_engine_card_is_named():
    text = (ENGINE / "CLAUDE.md").read_text(encoding="utf-8")
    named = set(agents_md.named_cards(text))
    shipped = {f"bin/cards/{p.name}" for p in (ENGINE / "bin" / "cards").glob("*.md")}
    assert shipped == named
