import json
from pathlib import Path

import pytest
from gate_helpers import decision, reason

HOOK = "guard_state_owners.py"


def write(path: Path) -> dict:
    return {"tool_name": "Write", "tool_input": {"file_path": str(path)}}


def test_owner_may_write_its_state_file(run_hook, instance_dir):
    event = write(instance_dir / "shared-context/sessions.json")
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "allow"


def test_non_owner_write_is_denied_naming_owner_and_writer(
    run_hook, instance_dir, home
):
    planner = str(home / "repo/acme/planning")
    event = write(instance_dir / "shared-context/sessions.json")
    result = run_hook(HOOK, event, project_dir=planner)
    assert decision(result) == "deny"
    assert reason(result) == (
        "Warden: sessions.json is owned by chief@personal; "
        "planner@acme may not write it."
    )


def test_undeclared_state_file_is_denied(run_hook, instance_dir):
    event = write(instance_dir / "shared-context/notes.md")
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "deny"


def test_files_outside_shared_context_are_ignored(run_hook, instance_dir, home):
    event = write(home / "repo/acme/planning/x.md")
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "allow"


def test_bash_write_into_shared_context_is_denied_but_reading_is_allowed(
    run_hook, instance_dir
):
    def bash(command: str) -> str:
        event = {"tool_name": "Bash", "tool_input": {"command": command}}
        return decision(run_hook(HOOK, event, project_dir=str(instance_dir)))

    assert bash("echo x > shared-context/sessions.json") == "deny"
    assert bash("cat shared-context/sessions.json 2>&1") == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "echo x >> shared-context/sessions.json",
        "printf x | tee -a shared-context/sessions.json",
        "cp /tmp/s.json shared-context/sessions.json",
        "mv shared-context/a.json /tmp/a.json",
        "rm -f shared-context/sessions.json",
        "sed -i 's/a/b/' shared-context/sessions.json",
        "ls && echo x > ./shared-context/sessions.json",
        # The shell hides the target: stay strict.
        "cd shared-context && echo x > sessions.json",
        "D=shared-context; cd $D && echo x > sessions.json",
        "F=shared-context/sessions.json; echo x > $F",
        'F=shared-context/s.json; cp /tmp/s "$F"',
        "ls shared-context/*.json | xargs rm",
        "find shared-context -name '*.tmp' -delete",
    ],
)
def test_shell_writes_that_reach_shared_context_are_denied(
    run_hook, instance_dir, command
):
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "deny"


@pytest.mark.parametrize(
    "command",
    [
        # Each shape was denied live before the target check (2026-10-20).
        'grep -n "shared-context" bin/x.py > /tmp/hits.txt',
        "python3 read.py shared-context/health.json > /tmp/out.txt 2>&1",
        "git status --short shared-context/ | wc -l; cp a.md /tmp/b.md",
        "cat shared-context/sessions.json | tee /tmp/copy.json",
        'cd /repo/x && grep -c "shared-context" a.md > /dev/null',
    ],
)
def test_shell_commands_that_only_read_shared_context_pass(
    run_hook, instance_dir, command
):
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "allow"


def test_broken_roster_fails_closed_for_state_writes(run_hook, instance_dir):
    (instance_dir / "roster.json").write_text("{")
    event = write(instance_dir / "shared-context/sessions.json")
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "deny"


def test_broken_roster_still_allows_writes_elsewhere(run_hook, instance_dir, home):
    (instance_dir / "roster.json").write_text("{")
    event = write(home / "repo/acme/planning/x.md")
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "allow"


# --[ after the state move: the engine's state folder ]-----------------------


def _moved(home: Path) -> Path:
    state = home / ".local/state/retinue"
    (state / "migrations").mkdir(parents=True, exist_ok=True)
    (state / "migrations/instance-slim.json").write_text('{"state": "moved"}')
    return state


def test_after_the_move_owners_apply_in_the_state_folder(run_hook, instance_dir, home):
    state = _moved(home)
    event = write(state / "sessions.json")
    owner = run_hook(HOOK, event, project_dir=str(instance_dir))
    other = run_hook(HOOK, event, project_dir=str(home / "repo/acme/planning"))
    assert decision(owner) == "allow"
    assert decision(other) == "deny"
    assert "owned by chief@personal" in reason(other)


def test_after_the_move_the_old_folder_is_no_longer_owned(run_hook, instance_dir, home):
    _moved(home)
    event = write(instance_dir / "shared-context/sessions.json")
    planner = str(home / "repo/acme/planning")
    assert decision(run_hook(HOOK, event, project_dir=planner)) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "echo x > ~/.local/state/retinue/sessions.json",
        'echo x > "$HOME/.local/state/retinue/sessions.json"',
        "cp /tmp/s.json {state}/sessions.json",
        "rm -f ~/.local/state/retinue/devtasks.json",
        "cd ~/.local/state/retinue && echo x > sessions.json",
        # The old name still counts after the move.
        "echo x > shared-context/sessions.json",
    ],
)
def test_after_the_move_shell_writes_into_the_state_folder_are_denied(
    run_hook, instance_dir, home, command
):
    state = _moved(home)
    command = command.format(state=state)
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    result = run_hook(HOOK, event, project_dir=str(instance_dir))
    assert decision(result) == "deny"
    assert "shell writes into the state folder" in reason(result)


@pytest.mark.parametrize(
    "command",
    [
        "cat ~/.local/state/retinue/sessions.json > /tmp/copy.json",
        "ls {state} | wc -l",
        # A sibling folder whose name only starts with the state folder's.
        "echo x > ~/.local/state/retinue-other/notes.txt",
    ],
)
def test_after_the_move_reads_and_siblings_pass(run_hook, instance_dir, home, command):
    state = _moved(home)
    command = command.format(state=state)
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "allow"


# --[ the notifier's settings are the operator's (self-notify D6) ]-----------

SECRETS = "~/." + "secrets/retinue/notify.conf"


def _edit(path: Path, old: str, new: str) -> dict:
    return {
        "tool_name": "Edit",
        "tool_input": {"file_path": str(path), "old_string": old, "new_string": new},
    }


def _write(path: Path, data: dict) -> dict:
    return {
        "tool_name": "Write",
        "tool_input": {"file_path": str(path), "content": json.dumps(data)},
    }


def test_an_edit_to_the_notify_key_is_denied(run_hook, instance_dir):
    event = _edit(instance_dir / "instance.json", '"notify": {}', '"notify": {"x": 1}')
    result = run_hook(HOOK, event, project_dir=str(instance_dir))
    assert decision(result) == "deny"
    assert "operator" in reason(result)


def test_a_write_that_changes_the_notify_key_is_denied(run_hook, instance_dir):
    path = instance_dir / "instance.json"
    data = json.loads(path.read_text())
    data["notify"] = {"channels": {"ntfy": {"enabled": True}}}
    assert (
        decision(run_hook(HOOK, _write(path, data), project_dir=str(instance_dir)))
        == "deny"
    )


def test_a_write_that_keeps_the_notify_key_passes(run_hook, instance_dir):
    path = instance_dir / "instance.json"
    data = json.loads(path.read_text())
    data["other"] = 1
    assert (
        decision(run_hook(HOOK, _write(path, data), project_dir=str(instance_dir)))
        == "allow"
    )


def test_an_edit_elsewhere_in_the_instance_file_passes(run_hook, instance_dir):
    event = _edit(instance_dir / "instance.json", '"a": 1', '"a": 2')
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "allow"


def test_the_notifier_secrets_file_is_refused(run_hook):
    event = {"tool_name": "Read", "tool_input": {"file_path": SECRETS}}
    assert decision(run_hook("guard_secrets.py", event)) == "deny"
