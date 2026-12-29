# ----------------------------------------------------------------------------
#  FILE     test_crossing_orgs.py
#  PURPOSE  Which providers text may cross from one org to another on.
#  PART OF  retinue
# ----------------------------------------------------------------------------
from pathlib import Path

import pytest
from provider_policy import crossing_refusal

ROSTER = {
    "org_providers": {
        "hub": ["local", "free", "subscription"],
        "corp": ["subscription", "copilot", "local"],
        "sister": ["subscription", "copilot"],
        "home": ["local", "free", "subscription", "copilot"],
    }
}
LOGINS = {"corp": "work", "sister": "work"}


class Loaded:
    def __init__(self):
        self.orchestrator = {"id": "boss@hub"}

    def org_of(self, cwd):
        return cwd.name or None

    def claude_config_dir(self, org):
        return LOGINS.get(org, "personal")


def allowed(source, target):
    cwd = Path("/r") / source
    return [
        p
        for p in ("local", "free", "copilot", "subscription")
        if crossing_refusal(Loaded(), ROSTER, target, p, cwd) is None
    ]


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ("corp", "corp", ["local", "free", "copilot", "subscription"]),
        ("hub", "home", ["local", "free", "copilot", "subscription"]),
        ("corp", "home", ["local"]),
        ("corp", "sister", ["local", "subscription"]),
        ("corp", "hub", ["local", "subscription"]),
        ("unlisted", "home", []),
    ],
)
def test_what_may_cross(source, target, expected):
    assert allowed(source, target) == expected


def test_no_caller_folder_restricts_nothing():
    assert crossing_refusal(Loaded(), ROSTER, "home", "free", None) is None
