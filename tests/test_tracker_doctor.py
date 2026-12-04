"""Doctor area `tracker` (task-tracker 2.4)."""

import json
from types import SimpleNamespace

import pytest
from doctor_checks.core import state_root
from doctor_checks.tracker import check_tracker


class FakeLoaded:
    def __init__(self, root, orgs):
        self.data = {"orgs": {name: {} for name in orgs}}
        self.records = orgs
        self.root = root

    def declared_tracker(self, org):
        return self.records[org]

    def tracker(self, org):
        record = self.records[org]
        return record if record and record.get("approved") else None

    def repo_root(self):
        return self.root


APPROVED = {"by": "operator", "on": "2026-12-03"}


def ctx_for(tmp_path, orgs):
    return SimpleNamespace(
        loaded=FakeLoaded(tmp_path / "repo", orgs),
        home=tmp_path / "inst",
        state_dir=tmp_path / "state",
    )


def linear(**extra):
    return {"kind": "linear", "workspace": "w", "teams": ["OPS"]} | extra


def statuses(results):
    return [r.status for r in results]


def test_an_org_without_a_tracker_is_not_reported(tmp_path):
    assert check_tracker(ctx_for(tmp_path, {"acme": None})) == []


def test_jira_is_green(tmp_path):
    record = {"kind": "jira", "workspace": "w", "teams": []}
    assert statuses(check_tracker(ctx_for(tmp_path, {"acme": record}))) == ["green"]


def test_linear_without_approval_is_red_and_names_the_fix(tmp_path):
    [result] = check_tracker(ctx_for(tmp_path, {"acme": linear()}))
    assert result.status == "red" and "approved" in result.fix


def test_approved_linear_without_its_server_is_amber(tmp_path):
    [result] = check_tracker(ctx_for(tmp_path, {"acme": linear(approved=APPROVED)}))
    assert result.status == "amber" and "opencode.json" in result.evidence


def server_config(tmp_path):
    root = tmp_path / "repo" / "acme"
    root.mkdir(parents=True)
    (root / "opencode.json").write_text(
        json.dumps({"mcp": {"linear": {"type": "remote", "url": "https://x.test/mcp"}}})
    )


def test_approved_linear_with_its_server_is_green(tmp_path):
    server_config(tmp_path)
    ctx = ctx_for(tmp_path, {"acme": linear(approved=APPROVED)})
    assert statuses(check_tracker(ctx)) == ["green"]


@pytest.mark.parametrize(
    "issues, expected",
    [(199, ["green"]), (200, ["green", "amber"]), (205, ["green", "amber"])],
)
def test_the_free_plan_cap_is_amber_from_eighty_percent(tmp_path, issues, expected):
    server_config(tmp_path)
    ctx = ctx_for(tmp_path, {"acme": linear(approved=APPROVED)})
    folder = state_root(ctx)
    folder.mkdir(parents=True)
    counts = {"acme": {"issues": issues, "cap": 250}}
    (folder / "tracker-counts.json").write_text(json.dumps(counts))
    results = check_tracker(ctx)
    assert statuses(results) == expected
    if issues >= 200:
        assert f"{issues} of 250" in results[1].evidence
