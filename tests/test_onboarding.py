import json

import migrate_onboarding
import onboarding
import pytest


def test_prompt_line_names_the_skill_and_passes_the_source_verbatim():
    line = onboarding.prompt_line({"skill": "onboard-dev", "source": "acme/rules"})
    assert "`onboard-dev` skill" in line
    assert "(source: acme/rules)" in line
    assert "source" not in onboarding.prompt_line({"skill": "onboard-dev"})
    assert "no onboarding" in onboarding.prompt_line("none")


def test_a_malformed_record_is_refused():
    with pytest.raises(onboarding.OnboardingError, match="must be"):
        onboarding.status({"orgs": {"acme": {"onboarding": {"source": "x"}}}}, "acme")


def test_migration_rewrites_old_records_and_reverses():
    data = {
        "orgs": {
            "acme": {"ip": "private", "lifecycle": {"context_repo": "rules", "onboarding": "onboard-dev"}},
            "globex": {"lifecycle": "none"},
            "personal": {"knowledge": []},
        }
    }  # fmt: skip
    changed = onboarding.migrate(data)
    assert len(changed) == 2
    assert data["orgs"]["acme"] == {
        "ip": "private",
        "onboarding": {"skill": "onboard-dev", "source": "rules"},
    }
    assert data["orgs"]["globex"] == {"onboarding": "none"}
    assert data["orgs"]["personal"] == {"knowledge": []}
    assert onboarding.migrate(data) == []  # idempotent
    onboarding.migrate(data, reverse=True)
    assert data["orgs"]["acme"]["lifecycle"] == {
        "context_repo": "rules",
        "onboarding": "onboard-dev",
    }
    assert data["orgs"]["globex"] == {"lifecycle": "none"}


def test_the_command_is_a_dry_run_until_apply(tmp_path):
    path = tmp_path / "instance.json"
    path.write_text(json.dumps({"orgs": {"acme": {"lifecycle": "none"}}}))
    assert migrate_onboarding.run(tmp_path, apply=False, reverse=False)
    assert "lifecycle" in path.read_text()
    assert migrate_onboarding.run(tmp_path, apply=True, reverse=False)
    assert json.loads(path.read_text()) == {"orgs": {"acme": {"onboarding": "none"}}}
