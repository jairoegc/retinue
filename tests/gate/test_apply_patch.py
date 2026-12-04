# Copilot's apply_patch hands the hooks ONE STRING instead of a dict. These
# tests pin that shape through all three guards that read file targets.

from pathlib import Path

import pytest
from gate_helpers import decision

SECRETS = "guard_secrets.py"
GRANTS = "guard_write_grants.py"
OWNERS = "guard_state_owners.py"


def patch_for(*headers: str) -> str:
    body = "\n".join(headers)
    return f"*** Begin Patch\n{body}\n@@\n-old\n+new\n*** End Patch"


def apply_patch(patch: str, cwd: Path | None = None) -> dict:
    event = {"tool_name": "apply_patch", "tool_input": patch}
    if cwd:
        event["cwd"] = str(cwd)
    return event


@pytest.fixture
def planner(home: Path) -> Path:
    path = home / "repo/acme/planning"
    path.mkdir(parents=True)
    return path


def test_apply_patch_string_does_not_crash_the_secrets_guard(run_hook):
    event = apply_patch(patch_for("*** Update File: src/app.py"))
    assert decision(run_hook(SECRETS, event)) == "allow"


def test_patch_touching_the_secrets_store_is_denied(run_hook):
    event = apply_patch(patch_for("*** Update File: ~/.secrets/acme/token"))
    assert decision(run_hook(SECRETS, event)) == "deny"


def test_patch_carrying_a_token_is_denied(run_hook):
    fake_key = "AKIA" + "Q" * 16
    event = apply_patch(patch_for("*** Add File: notes.txt") + f"\n+{fake_key}")
    assert decision(run_hook(SECRETS, event)) == "deny"


def test_patch_renaming_onto_the_secrets_store_is_denied(run_hook):
    event = apply_patch(
        patch_for("*** Update File: a.txt", "*** Move to: ~/.secrets/a.txt")
    )
    assert decision(run_hook(SECRETS, event)) == "deny"


def test_patch_inside_the_agent_home_is_allowed(run_hook, planner):
    event = apply_patch(patch_for(f"*** Add File: {planner}/notes.md"), cwd=planner)
    assert decision(run_hook(GRANTS, event, project_dir=str(planner))) == "allow"


def test_patch_outside_home_and_grants_is_denied(run_hook, planner, home):
    outside = home / "repo/acme/elsewhere/a.py"
    event = apply_patch(patch_for(f"*** Update File: {outside}"), cwd=planner)
    assert decision(run_hook(GRANTS, event, project_dir=str(planner))) == "deny"


def test_one_bad_file_in_a_multi_file_patch_denies_the_whole_patch(
    run_hook, planner, home
):
    outside = home / "repo/acme/elsewhere/a.py"
    event = apply_patch(
        patch_for(f"*** Add File: {planner}/ok.md", f"*** Delete File: {outside}"),
        cwd=planner,
    )
    assert decision(run_hook(GRANTS, event, project_dir=str(planner))) == "deny"


def test_patch_naming_no_file_is_denied_by_the_grants_guard(run_hook, planner):
    event = apply_patch("garbage that names no file", cwd=planner)
    assert decision(run_hook(GRANTS, event, project_dir=str(planner))) == "deny"


def test_patch_into_state_by_a_non_owner_is_denied(run_hook, planner, instance_dir):
    target = instance_dir / "shared-context/sessions.json"
    event = apply_patch(patch_for(f"*** Update File: {target}"), cwd=planner)
    assert decision(run_hook(OWNERS, event, project_dir=str(planner))) == "deny"


def test_patch_outside_state_passes_the_owner_guard(run_hook, planner):
    event = apply_patch(patch_for("*** Update File: src/app.py"), cwd=planner)
    assert decision(run_hook(OWNERS, event, project_dir=str(planner))) == "allow"
