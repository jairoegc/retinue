import json
import subprocess
import time
from pathlib import Path

import pytest
from gate_helpers import decision, reason

HOOK = "guard_write_grants.py"


@pytest.fixture
def planner(home: Path) -> Path:
    path = home / "repo/acme/planning"
    path.mkdir(parents=True)
    return path


@pytest.fixture
def shared(home: Path, instance_dir: Path) -> Path:
    folder = home / "share/Purchases"
    (folder / "2026").mkdir(parents=True)
    (home / "share/Other").mkdir()
    records = [
        {
            "id": "p-purchases",
            "agent": "planner@acme",
            "path": str(folder),
            "added": "x",
        },
        {
            "id": "p-other",
            "agent": "planner@acme",
            "path": str(home / "share/Other"),
            "routine": "weekly",
            "added": "x",
        },
    ]
    (instance_dir / "grants.json").write_text(json.dumps({"grants": records}))
    return folder


def write(path: Path) -> dict:
    return {"tool_name": "Write", "tool_input": {"file_path": str(path)}}


def bash(command: str, cwd: Path) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}


def test_write_inside_a_grant_is_allowed(run_hook, planner, shared):
    event = write(shared / "2026/a.xlsx")
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "allow"


def test_write_in_home_needs_no_grant(run_hook, planner):
    event = write(planner / "drafts/x.md")
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "allow"


def test_write_outside_is_denied_with_a_draft_id(run_hook, planner, shared, home):
    result = run_hook(HOOK, write(home / "x/y.md"), project_dir=str(planner))
    assert decision(result) == "deny"
    assert "no grant covers it" in reason(result)
    assert "approve " in reason(result)


def test_approval_lets_one_identical_write_through(run_hook, planner, shared, home):
    event = write(home / "x/y.md")
    first = run_hook(HOOK, event, project_dir=str(planner))
    approval_id = reason(first).split("draft id ")[1][:12]
    markers = home / ".local/state/retinue/approvals"
    markers.mkdir(parents=True)
    (markers / approval_id).write_text(str(time.time()))
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "allow"
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "deny"


def test_delegated_run_gets_no_draft_id(run_hook, planner, shared, home):
    result = run_hook(
        HOOK, write(home / "x/y.md"), delegated=True, project_dir=str(planner)
    )
    assert decision(result) == "deny"
    assert "can't use approvals" in reason(result)


def test_orchestrator_is_exempt(run_hook, instance_dir, home):
    event = write(home / "repo/agents/retinue/bin/x.py")
    assert decision(run_hook(HOOK, event, project_dir=str(instance_dir))) == "allow"


# --- sessions in no roster agent's home: fenced to their own folder ---------


def git_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_plain_folder_writes_inside_itself(run_hook, home):
    folder = home / "elsewhere"
    folder.mkdir()
    event = write(folder / "notes/y.md")
    assert decision(run_hook(HOOK, event, project_dir=str(folder))) == "allow"


def test_plain_folder_write_outside_is_denied_with_a_draft_id(run_hook, home):
    folder = home / "elsewhere"
    folder.mkdir()
    result = run_hook(HOOK, write(home / "x/y.md"), project_dir=str(folder))
    assert decision(result) == "deny"
    assert "outside this session's folder" in reason(result)
    assert "approve " in reason(result)


def test_unregistered_repo_is_fenced_to_its_work_tree(run_hook, home):
    repo = git_repo(home / "repo/thirdparty/some-repo")
    sub = repo / "src"
    sub.mkdir()
    inside = run_hook(HOOK, write(repo / "README.md"), project_dir=str(sub))
    assert decision(inside) == "allow"
    outside = write(home / "repo/agents/admin/notes.md")
    assert decision(run_hook(HOOK, outside, project_dir=str(sub))) == "deny"


def test_linked_worktree_is_its_own_folder(run_hook, home):
    main = git_repo(home / "repo/thirdparty/main")
    for args in (
        ["commit", "-q", "--allow-empty", "-m", "x"],
        ["worktree", "add", "-q", str(home / "repo/thirdparty/wt")],
    ):
        subprocess.run(
            [
                "git",
                "-C",
                str(main),
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@t",
                *args,
            ],
            check=True,
        )
    wt = home / "repo/thirdparty/wt"
    assert decision(run_hook(HOOK, write(wt / "a.py"), project_dir=str(wt))) == "allow"
    assert decision(run_hook(HOOK, write(main / "a.py"), project_dir=str(wt))) == "deny"


def test_home_folder_session_has_no_own_folder(run_hook, home):
    result = run_hook(HOOK, write(home / "notes.txt"), project_dir=str(home))
    assert decision(result) == "deny"
    assert "not a work folder" in reason(result)


def test_plain_folder_hidden_shell_target_is_denied(run_hook, home):
    folder = home / "elsewhere"
    folder.mkdir()
    event = bash('echo hi > "$OUT"', folder)
    assert decision(run_hook(HOOK, event, project_dir=str(folder))) == "deny"


def test_plain_folder_shell_write_inside_is_allowed(run_hook, home):
    folder = home / "elsewhere"
    folder.mkdir()
    event = bash("echo hi > out.txt", folder)
    assert decision(run_hook(HOOK, event, project_dir=str(folder))) == "allow"


def test_plain_folder_delegated_write_outside_has_no_draft(run_hook, home):
    folder = home / "elsewhere"
    folder.mkdir()
    result = run_hook(
        HOOK, write(home / "x.md"), delegated=True, project_dir=str(folder)
    )
    assert decision(result) == "deny"
    assert "approve " not in reason(result)


def test_unreadable_grants_leave_only_home_open(run_hook, planner, instance_dir, home):
    (instance_dir / "grants.json").write_text("{broken")
    (home / "share/Purchases").mkdir(parents=True)
    denied = run_hook(HOOK, write(home / "share/Purchases/a"), project_dir=str(planner))
    assert decision(denied) == "deny"
    assert "unreadable" in reason(denied)
    allowed = run_hook(HOOK, write(planner / "a.md"), project_dir=str(planner))
    assert decision(allowed) == "allow"


def test_routine_scoped_grant_applies_only_in_its_routine(
    run_hook, planner, shared, home, monkeypatch
):
    event = write(home / "share/Other/a.md")
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "deny"
    monkeypatch.setenv("RETINUE_ROUTINE", "weekly")
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "echo x > /tmp/elsewhere/out.txt",
        "cp drafts/a.pdf /tmp/elsewhere/",
        "rm -f /tmp/elsewhere/a",
        "cd /tmp/elsewhere && echo x > a.txt",
        "sed -i 's/a/b/' /tmp/elsewhere/a.txt",
        "find /tmp -name x -delete",
        "ls | xargs rm",
        "echo x > $OUT",
    ],
)
def test_shell_writes_outside_are_denied(run_hook, planner, shared, command):
    event = bash(command, planner)
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "pdftotext -layout '/mnt/c/x/receipt.pdf' - 2>/dev/null",
        "cp /mnt/c/x/receipt.pdf drafts/",
        "echo 'a > b' && cat x",
        "python3 -c \"print('x>y')\"",
        "echo ok > drafts/out.txt",
    ],
)
def test_shell_reads_and_home_writes_pass(run_hook, planner, shared, command):
    event = bash(command, planner)
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "allow"


def test_shell_write_into_a_grant_passes(run_hook, planner, shared):
    event = bash(f"cp drafts/a.pdf '{shared}/2026/'", planner)
    assert decision(run_hook(HOOK, event, project_dir=str(planner))) == "allow"


def pending_record(home: Path, result: dict) -> dict:
    approval_id = reason(result).split("draft id ")[1][:12]
    folder = home / ".local/state/retinue" / "pending"
    return json.loads((folder / f"{approval_id}.json").read_text())


def test_a_denied_write_records_a_waiting_draft_for_the_pets(
    run_hook, planner, shared, home
):
    result = run_hook(HOOK, write(home / "x/y.md"), project_dir=str(planner))
    record = pending_record(home, result)
    assert record["target"] == "write" and record["tool"] == "Write"
    assert record["cwd"] == str(planner)


def test_the_waiting_draft_holds_no_path(run_hook, planner, shared, home):
    result = run_hook(HOOK, write(home / "x/y.md"), project_dir=str(planner))
    assert "y.md" not in json.dumps(pending_record(home, result))


def test_write_block_is_card_first_when_cards_are_on(
    run_hook, planner, shared, home, instance_dir, sync_policy
):
    path = instance_dir / "instance.json"
    data = json.loads(path.read_text())
    data["services"]["gate"]["approval_cards"] = True
    path.write_text(json.dumps(data))
    sync_policy()
    text = reason(run_hook(HOOK, write(home / "x/y.md"), project_dir=str(planner)))
    assert "draft id" in text and "on the approval card" in text
    assert "reply `approve" not in text


def test_write_block_keeps_the_typed_form_when_cards_are_off(
    run_hook, planner, shared, home
):
    text = reason(run_hook(HOOK, write(home / "x/y.md"), project_dir=str(planner)))
    assert "draft id" in text and "reply `approve" in text
