"""Runtime state paths: the resolver, the migration, the doctor check, writers."""

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import migrate_state
import pytest
import state_paths
from doctor_checks.core import AMBER, GREEN
from doctor_checks.state import check_state

ENGINE = Path(__file__).resolve().parent.parent
OLD = state_paths.OLD_FOLDER


def mark(state: Path, value: str = state_paths.MOVED) -> None:
    path = state_paths.marker_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"state": value}))


# --[ 1. resolver ]-----------------------------------------------------------


def test_without_a_marker_the_old_folder_is_the_root(tmp_path):
    home, state = tmp_path / "inst", tmp_path / "state"
    assert not state_paths.moved(state)
    assert state_paths.state_root(home, state) == home / OLD
    assert state_paths.state_path(home, "sessions.json", state) == (
        home / OLD / "sessions.json"
    )


def test_with_the_marker_the_state_folder_is_the_root(tmp_path):
    home, state = tmp_path / "inst", tmp_path / "state"
    mark(state)
    assert state_paths.moved(state)
    assert state_paths.state_root(home, state) == state
    assert state_paths.state_path(home, "checks/brief/runs.json", state) == (
        state / "checks/brief/runs.json"
    )


@pytest.mark.parametrize("text", ['{"state": "rolled-back"}', "{", "[]"])
def test_a_marker_that_does_not_say_moved_keeps_the_old_root(tmp_path, text):
    home, state = tmp_path / "inst", tmp_path / "state"
    state_paths.marker_path(state).parent.mkdir(parents=True)
    state_paths.marker_path(state).write_text(text)
    assert state_paths.state_root(home, state) == home / OLD


def test_default_state_is_the_engine_state_folder_under_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(state_paths, "default_state", state_paths.product.state_dir)
    mark(tmp_path / ".local/state/retinue")
    assert (
        state_paths.state_root(tmp_path / "inst") == tmp_path / ".local/state/retinue"
    )


def test_preferences_prefer_the_instance_copy(tmp_path):
    home, state = tmp_path / "inst", tmp_path / "state"
    mark(state)
    assert state_paths.preferences_path(home, state) == (
        state / "checks/brief/preferences.md"
    )
    (home / "brief").mkdir(parents=True)
    (home / "brief/preferences.md").write_text("calm")
    assert state_paths.preferences_path(home, state) == home / "brief/preferences.md"


# --[ 2. migration ]----------------------------------------------------------


def seed(home: Path) -> dict:
    files = {
        "sessions.json": '{"a": "ses_1"}',
        "spawned.json": "{}",
        "delegations/2026-11.jsonl": '{"ts": 1}\n',
        "opencode-ledger/2026-11.jsonl": '{"ts": 2}\n',
        "checks/brief/runs.json": "{}",
        "checks/brief/preferences.md": "short please",
        "devtasks.json": '{"ACME-1": {"state": "open"}}',
    }
    for rel, text in files.items():
        path = home / OLD / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (home / OLD / ".gitkeep").write_text("")
    return files


@pytest.fixture
def world(tmp_path, monkeypatch):
    home, state = tmp_path / "inst", tmp_path / "state"
    home.mkdir()
    # The engine's own files, which the migration never touches.
    (state / "approvals").mkdir(parents=True)
    (state / "mailbox.sqlite3").write_text("db")
    refreshed = []
    monkeypatch.setattr(migrate_state, "refresh_policy", refreshed.append)
    return {"home": home, "state": state, "files": seed(home), "refreshed": refreshed}


def test_plan_lists_every_file_and_moves_nothing(world):
    home, state = world["home"], world["state"]
    items = migrate_state.plan(home, state)
    assert sorted(i["path"] for i in items) == sorted(world["files"])
    assert {i["status"] for i in items} == {"new"}
    prefs = next(i for i in items if i["path"] == "checks/brief/preferences.md")
    assert prefs["dest"] == str(home / "brief/preferences.md")
    assert not (state / "sessions.json").exists()
    assert not state_paths.moved(state)
    lines = migrate_state.plan_lines(items, home, state)
    assert lines[-1].startswith(f"{len(world['files'])} files")


def test_run_copies_verifies_backs_up_and_flips_the_marker(world):
    home, state = world["home"], world["state"]
    items = migrate_state.run(home, state, allow_running=True)
    assert len(items) == len(world["files"])
    for rel, text in world["files"].items():
        dest = (
            home / "brief/preferences.md"
            if rel == "checks/brief/preferences.md"
            else state / rel
        )
        assert dest.read_text() == text
        assert (migrate_state.backup_dir(home) / rel).read_text() == text
    assert state_paths.moved(state)
    assert migrate_state.old_files(home) == []
    assert (home / OLD / ".gitkeep").exists()
    assert (state / "mailbox.sqlite3").read_text() == "db"
    record = state_paths.read_marker(state)
    assert record["instance"] == str(home) and len(record["files"]) == len(items)
    assert world["refreshed"] == [home]
    # Idempotent: a second run does nothing.
    assert migrate_state.run(home, state, allow_running=True) == []


def test_run_refuses_a_destination_with_other_content(world):
    home, state = world["home"], world["state"]
    (state / "sessions.json").write_text('{"other": 1}')
    with pytest.raises(migrate_state.MigrationError, match="sessions.json"):
        migrate_state.run(home, state, allow_running=True)
    assert not state_paths.moved(state)
    assert (home / OLD / "sessions.json").exists()
    assert not (state / "devtasks.json").exists()


def test_run_accepts_a_destination_with_the_same_content(world):
    home, state = world["home"], world["state"]
    (state / "spawned.json").write_text("{}")
    assert migrate_state.run(home, state, allow_running=True)
    assert state_paths.moved(state)


def test_run_refuses_while_the_server_runs(world):
    def active(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="active\n")

    with pytest.raises(migrate_state.MigrationError, match="is running"):
        migrate_state.run(world["home"], world["state"], run_cmd=active)
    assert not state_paths.moved(world["state"])


def test_run_refuses_when_the_server_state_is_unknown(world):
    def missing(cmd, **kwargs):
        raise FileNotFoundError(cmd[0])

    with pytest.raises(migrate_state.MigrationError, match="cannot tell"):
        migrate_state.run(world["home"], world["state"], run_cmd=missing)


def test_rollback_restores_the_live_files_and_removes_the_marker(world):
    home, state = world["home"], world["state"]
    migrate_state.run(home, state, allow_running=True)
    # Written after the move: rollback carries it back too.
    (state / "delegations/2026-12.jsonl").write_text('{"ts": 3}\n')
    restored = migrate_state.rollback(home, state, allow_running=True)
    assert len(restored) == len(world["files"])  # preferences stay in brief/
    assert not state_paths.moved(state)
    assert (home / OLD / "delegations/2026-12.jsonl").exists()
    assert (home / OLD / "sessions.json").read_text() == world["files"]["sessions.json"]
    assert not (state / "sessions.json").exists()
    assert not (state / "delegations").exists()
    assert (state / "mailbox.sqlite3").exists() and (state / "approvals").is_dir()
    assert not migrate_state.backup_dir(home).exists()
    # The preferences stay configuration in the instance and still win.
    assert state_paths.preferences_path(home, state) == home / "brief/preferences.md"
    # A new run starts clean after a rollback.
    assert migrate_state.run(home, state, allow_running=True)


def test_status_names_leftovers_after_the_move(world):
    home, state = world["home"], world["state"]
    assert migrate_state.status_lines(home, state)[0].startswith("not moved")
    migrate_state.run(home, state, allow_running=True)
    (home / OLD / "devtasks.json").write_text("{}")
    lines = migrate_state.status_lines(home, state)
    assert lines[0].startswith("moved on")
    assert any(
        line.startswith("leftover") and "devtasks.json" in line for line in lines
    )


def test_main_plan_and_status_run_from_the_command_line(world, monkeypatch, capsys):
    monkeypatch.setattr(state_paths, "default_state", lambda: world["state"])
    assert migrate_state.main(["plan", "--instance", str(world["home"])]) == 0
    assert "conflicts" in capsys.readouterr().out
    assert migrate_state.main(["status", "--instance", str(world["home"])]) == 0


# --[ 3. doctor ]-------------------------------------------------------------


class Ctx:
    def __init__(self, home: Path, state: Path) -> None:
        self.home, self.state_dir = home, state


def test_doctor_reports_the_marker_and_leftovers(world):
    home, state = world["home"], world["state"]
    [before] = check_state(Ctx(home, state))
    assert before.status == GREEN and "not moved" in before.evidence
    migrate_state.run(home, state, allow_running=True)
    [after] = check_state(Ctx(home, state))
    assert after.status == GREEN and "moved" in after.evidence
    (home / OLD / "devtasks.json").write_text("{}")
    [left] = check_state(Ctx(home, state))
    assert left.status == AMBER
    assert str(home / OLD / "devtasks.json") in left.evidence
    assert left.fix == "python3 bin/migrate_state.py status"


# --[ 4. writers after the move ]---------------------------------------------

WRITERS = textwrap.dedent(
    """
    import json, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import delegate, devtask, ledger, runtime, schedule, spawn
    delegate.save_session("chief@personal", "ses_abc")
    devtask.save_tasks({"ACME-1": {"state": "open"}})
    schedule.save_jobs({})
    ledger.append(runtime.LEDGER_PATH, {"at": 1800000000, "agent": "x"})
    ledger.append(runtime.DELEGATIONS_DIR, {"at": 1800000000, "agent": "x"})
    spawn.record("ses_abc", "chief: t", sys.argv[2])
    print(json.dumps({
        "sessions": str(runtime.SESSIONS_PATH),
        "spawned": str(spawn.SPAWNED_PATH),
        "tasks": str(devtask.TASKS_PATH),
        "schedule": str(schedule.SCHEDULE_PATH),
    }))
    """
)


def test_writers_land_in_the_state_folder_and_never_in_the_instance(tmp_path):
    home = tmp_path / "home"
    inst = home / "inst"
    shutil.copytree(ENGINE / "instance.example", inst)
    (inst / OLD).mkdir(exist_ok=True)
    pointer = home / ".config/retinue/instance"
    pointer.parent.mkdir(parents=True)
    pointer.symlink_to(inst)
    state = home / ".local/state/retinue"
    mark(state)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RETINUE_")}
    env.update(
        HOME=str(home),
        RETINUE_GATE_DIR=os.environ["RETINUE_GATE_DIR"],
        PYTHONDONTWRITEBYTECODE="1",
    )
    env["RETINUE_GATE_POLICY"] = str(tmp_path / "gate.json")
    done = subprocess.run(
        [sys.executable, "-c", WRITERS, str(ENGINE / "bin"), str(tmp_path)],
        env=env, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    paths = json.loads(done.stdout.strip().splitlines()[-1])
    for path in paths.values():
        assert Path(path).is_relative_to(state), path
        assert Path(path).exists(), path
    assert list((state / "opencode-ledger").iterdir())
    assert list((state / "delegations").iterdir())
    assert [p for p in (inst / OLD).rglob("*")] == []
