from pathlib import Path

import pytest
from gate_helpers import decision, reason

# Copilot names the file `path` and the body `file_text`; the VS Code agent
# host sends a shell call's input as a bare string. Shapes seen in real runs.

GRANTS = "guard_write_grants.py"
EXTERNAL = "guard_external_writes.py"
OWNERS = "guard_state_owners.py"


@pytest.fixture
def planner(home: Path) -> Path:
    path = home / "repo/acme/planning"
    path.mkdir(parents=True)
    return path


def copilot_write(path: Path) -> dict:
    return {"tool_name": "Write", "tool_input": {"path": str(path), "file_text": "x"}}


def test_copilot_write_inside_home_is_allowed(run_hook, planner):
    event = copilot_write(planner / "notes.md")
    assert decision(run_hook(GRANTS, event, project_dir=str(planner))) == "allow"


def test_copilot_write_outside_home_is_denied_like_claudes(run_hook, planner, home):
    result = run_hook(GRANTS, copilot_write(home / "x/y.md"), project_dir=str(planner))
    assert decision(result) == "deny"
    assert "no grant covers it" in reason(result)


@pytest.mark.parametrize("hook", [GRANTS, EXTERNAL, OWNERS])
def test_string_shell_input_never_crashes_a_guard(run_hook, planner, hook):
    event = {"tool_name": "Bash", "tool_input": "echo hi", "cwd": str(planner)}
    result = run_hook(hook, event, project_dir=str(planner))
    assert decision(result) == "allow"


def test_string_shell_push_is_blocked_with_a_draft_id(run_hook, planner):
    event = {
        "tool_name": "Bash",
        "tool_input": "git push origin HEAD",
        "cwd": str(planner),
    }
    result = run_hook(EXTERNAL, event, project_dir=str(planner))
    assert decision(result) == "deny"
    assert "draft id" in reason(result)


def test_string_shell_write_outside_home_is_denied(run_hook, planner, home):
    event = {
        "tool_name": "Bash",
        "tool_input": f"echo x > {home}/elsewhere.txt",
        "cwd": str(planner),
    }
    result = run_hook(GRANTS, event, project_dir=str(planner))
    assert decision(result) == "deny"
    assert "no grant covers it" in reason(result)


@pytest.mark.parametrize("hook", [GRANTS, EXTERNAL, OWNERS])
def test_unreadable_shell_input_blocks_and_names_the_shape(run_hook, planner, hook):
    event = {"tool_name": "Bash", "tool_input": ["git", "push"], "cwd": str(planner)}
    result = run_hook(hook, event, project_dir=str(planner))
    assert decision(result) == "deny"
    assert "list" in reason(result)
