"""The pets annotations: what retinue hands the standalone pulse.

The golden household here is the one the pets repo's stream golden used:
the pets repo feeds `annotations_golden.json` to its pulse and must stream
those bytes. Regenerate only with the contract:
`ANNOTATIONS_GOLDEN_WRITE=1 pytest tests/test_annotate.py`.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import annotate
import pet_looks
import pytest

import roles

ENGINE = Path(__file__).resolve().parent.parent
# The admin carries its own role text (agent.json `role_md`); the engine
# ships no `admin` role, so the household's steward gets it here.
CATALOG = {
    **roles.load_catalog(ENGINE, Path("/nonexistent")),
    "admin": roles.Role(name="admin", source="agent:admin",
                        folder=Path("/root-of-the-household/steward"),
                        persona=True),
}  # fmt: skip
NOW = 1_800_000_000.0
ROOT = Path("/root-of-the-household")
GOLDEN = Path(__file__).parent / "fixtures" / "annotations_golden.json"

LOOKS = {
    "admin": {"name": "Steward", "colour": "#b5651d", "glyph": "♔",
              "arrive": "walk-in-east", "greet": "What needs preparing?"},
    "gate": {"name": "Warden", "colour": None, "glyph": "⚖",
             "arrive": "bogus", "greet": "Show me."},
    "planner": {"name": "Plan", "colour": "#123456", "glyph": "◆",
                "arrive": "from-shadow", "greet": "Where to?"},
}  # fmt: skip


def golden_roster(root: Path) -> dict:
    return {
        "agents": {
            "chief@personal": {"role": "orchestrator", "home": str(root / "chief")},
            "warden@personal": {"role": "gate", "home": str(root / "warden"),
                                "persona": "Warden"},
            "steward@personal": {"role": "admin", "home": str(root / "steward")},
            "docs@personal": {"role": "docs", "home": str(root / "docs")},
            "healer@personal": {"role": "doctor", "home": str(root / "healer")},
            "plan@acme": {"role": "planner", "home": str(root / "acme/planning"),
                          "persona": "Plan"},
            "app@acme": {"role": "developer", "home": str(root / "acme/app")},
            "tool@acme": {"role": "developer", "home": str(root / "acme/tool")},
        }
    }  # fmt: skip


HEALTH = {"app@acme": "red", "plan@acme": "amber", "chief@personal": "green"}
ROWS = [
    {"agent": "docs@personal", "at": NOW - 60, "error": "Usage limit reached"},
    {"agent": "chief@personal", "at": NOW - 30},
]
# The OpenCode server's location, neutral under the golden root (oc_service).
OPENCODE = {
    "unit": f"{ROOT}/.config/systemd/user/retinue-opencode.service",
    "env_file": f"{ROOT}/.local/share/retinue/opencode/server-retinue/server.env",
}


def golden(root: Path = ROOT) -> dict:
    return annotate.build(
        agents=golden_roster(root)["agents"],
        looks=LOOKS,
        catalog=CATALOG,
        health=HEALTH,
        limits=annotate.limits_from(ROWS, NOW),
        delegated_env="RETINUE_DELEGATED",
        summoner_env="RETINUE_SUMMONER",
        now=NOW,
        opencode=OPENCODE,
    )


def test_the_golden_household_annotates_to_the_golden_file():
    text = json.dumps(golden(), indent=1, ensure_ascii=False) + "\n"
    if os.environ.get("ANNOTATIONS_GOLDEN_WRITE") == "1":
        GOLDEN.write_text(text)
    assert text == GOLDEN.read_text()


def test_the_header_names_the_contract_and_its_lifetime():
    doc = golden()
    assert (doc["contract"], doc["version"], doc["written_at"]) == (
        "annotations",
        1,
        NOW,
    )
    assert doc["ttl"] == annotate.TTL_SECONDS
    assert doc["delegations"] == {
        "env": "RETINUE_DELEGATED", "summoner_env": "RETINUE_SUMMONER"
    }  # fmt: skip
    assert doc["opencode"] == OPENCODE


def test_agents_carry_folder_label_look_and_worker():
    agents = golden()["agents"]
    assert agents["steward@personal"] == {
        "folder": str(ROOT / "steward"), "role": "admin", "worker": False,
        "persona": None, "label": "Steward",
        "look": {"colour": "#b5651d", "glyph": "♔", "arrive": "walk-in-east",
                 "greet": "What needs preparing?"},
    }  # fmt: skip
    # A developer shows its repo's folder name, never its org, in grey.
    assert agents["app@acme"]["label"] == "app"
    assert agents["app@acme"]["worker"] is True
    assert agents["app@acme"]["look"]["colour"] == pet_looks.WORKER_COLOUR
    # No cast card: the role name and the role colour.
    assert agents["docs@personal"]["label"] == "docs"
    assert agents["docs@personal"]["look"]["colour"] == pet_looks.ROLE_COLOURS["docs"]


def test_visitors_come_from_the_role_holder_or_the_role_default():
    visitors = golden()["visitors"]
    assert visitors["gate"]["label"] == "Warden"
    assert visitors["gate"]["look"]["arrive"] == "fade"  # "bogus" is not an arrival
    assert visitors["doctor"] == {
        "label": "doctor",
        "look": {"colour": pet_looks.ROLE_COLOURS["doctor"], "glyph": None,
                 "arrive": "fade", "greet": None},
    }  # fmt: skip
    nobody = annotate.visitor_records({}, {}, CATALOG)
    assert nobody["gate"]["label"] == "gate"


def test_limits_keep_only_a_recent_last_limit_error():
    rows = [
        {"agent": "a", "at": NOW - 60, "error": "Usage LIMIT reached"},
        {"agent": "b", "at": NOW - 700, "error": "limit"},  # too old
        {"agent": "c", "at": NOW - 60, "error": "limit"},
        {"agent": "c", "at": NOW - 10},  # the last run of c worked
        {"agent": "d", "at": NOW - 10, "error": "timeout"},  # not a limit
    ]
    assert annotate.limits_from(rows, NOW) == {"a": NOW - 60 + 600}


def test_agents_without_a_home_or_a_known_role_are_left_out():
    agents = {"x@o": {"role": "planner"}, "y@o": {"role": "nosuch", "home": "/y"}}
    doc = annotate.build(agents, {}, CATALOG, {"x@o": "red", "z@o": "red"}, {},
                         "E", "S", NOW)  # fmt: skip
    assert doc["agents"] == {}
    assert doc["health"] == {"x@o": "red"}  # only roster agents


def test_write_is_atomic_and_leaves_no_temporary(tmp_path):
    path = tmp_path / "state/annotations.json"
    annotate.write({"a": 1}, path)
    annotate.write({"a": 2}, path)
    assert json.loads(path.read_text()) == {"a": 2}
    assert sorted(p.name for p in path.parent.iterdir()) == [
        "annotations.json", "annotations.lock"
    ]  # fmt: skip


def test_refresh_never_raises(tmp_path, caplog):
    broken = SimpleNamespace(home=tmp_path, roster={}, catalog={})
    assert annotate.refresh(broken, tmp_path / "a.json") is False
    assert "annotations not written" in caplog.text


def test_from_instance_reads_health_and_the_delegation_log(tmp_path, monkeypatch):
    from datetime import timezone

    import ledger

    shared = tmp_path / "shared-context"
    shared.mkdir()
    (shared / "health.json").write_text(json.dumps({"agents": HEALTH}))
    for row in ROWS:
        ledger.append(shared / "delegations", row, timezone.utc)
    loaded = SimpleNamespace(
        home=tmp_path, roster=golden_roster(ROOT), catalog=CATALOG,
        service=lambda name: {"delegated_env": "RETINUE_DELEGATED"},
    )  # fmt: skip
    monkeypatch.setattr(pet_looks, "cast_looks", lambda loaded: LOOKS)
    monkeypatch.setattr(annotate, "opencode_location", lambda: OPENCODE)
    assert annotate.from_instance(loaded, NOW) == golden()


@pytest.mark.parametrize("argv", [[], ["nope"]])
def test_usage(argv, capsys):
    assert annotate.main(argv) == 2


def test_a_failed_delegation_refreshes_the_annotations(tmp_path, monkeypatch):
    import delegate

    monkeypatch.setattr(delegate, "DELEGATIONS_DIR", tmp_path / "delegations")
    calls = []
    monkeypatch.setattr(
        annotate, "refresh", lambda loaded=None, path=None: calls.append(1)
    )
    delegate.log_delegation("x@y", None, False)
    assert calls == []
    delegate.log_delegation("x@y", None, False, error="Usage limit reached")
    assert calls == [1]
