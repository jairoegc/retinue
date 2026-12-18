import dataclasses
import datetime
import json
import os
import time
from pathlib import Path

import doctor
import instance
import pytest

GATE_FILES = (
    "guard_secrets.py",
    "guard_external_writes.py",
    "guard_write_grants.py",
    "record_approval.py",
)


def settings_for(hook_dir: Path) -> dict:
    return {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": f'python3 "{hook_dir / name}"'}
        for name in GATE_FILES]}]}}  # fmt: skip


def login(fake, config_dir: Path, email: str | None, plan: str | None = None) -> None:
    # What `claude auth status` prints for a directory (email None = logged out,
    # unless a plan is given: team logins are logged in with no email).
    body = {"loggedIn": email is not None or plan is not None}
    if email:
        body["email"] = email
    if plan:
        body["subscriptionType"] = plan
    command = ("env", f"CLAUDE_CONFIG_DIR={config_dir}", str(doctor.CLAUDE_BIN),
               "auth", "status")  # fmt: skip
    fake.answers[command] = (0, json.dumps(body))


class Fake:
    """Answers system commands; anything unlisted succeeds quietly."""

    def __init__(self) -> None:
        self.answers = {}
        self.sessions = {}

    def run(self, command: list) -> tuple:
        return self.answers.get(tuple(command), (0, ""))

    def live(self) -> dict:
        return self.sessions


@pytest.fixture
def world(tmp_path, monkeypatch):
    # A minimal healthy setup: instance, one gated agent repo, hooks on disk.
    # The gate pin has its own tests (test_gate_pin.py); here it is at the pin.
    import gate_pin

    monkeypatch.setattr(
        gate_pin, "compare", lambda engine: [(True, "gate checkout at the pin")]
    )
    hooks = tmp_path / "gate"
    hooks.mkdir()
    for name in GATE_FILES:
        (hooks / name).write_text("")
    home = tmp_path / "inst"
    (home / "prompts").mkdir(parents=True)
    (home / "shared-context").mkdir()
    for name in ("delegation-note", "handoff-note", "check", "dev-task"):
        (home / "prompts" / f"{name}.txt").write_text("x\n")
    # The OpenCode binary the shell entry points resolve: a real executable,
    # so the area is green without depending on what this machine's PATH has.
    shell_bin = tmp_path / "bin" / "opencode"
    shell_bin.parent.mkdir()
    shell_bin.write_text("#!/bin/sh\n")
    shell_bin.chmod(0o755)
    (home / "instance.json").write_text(json.dumps({
        "operator": {"name": "Op", "timezone": "UTC"}, "orgs": {},
        "orchestrator": {"id": "chief@p", "display": "Chief", "session_prefix": "chief"},
        "unit_prefix": "retinue-job",
        "opencode": {"bin": str(shell_bin)},
        "services": {"gate": {"agent": "warden@p", "settings": "x", "delegated_env": "D"},
                  "swarm": {"agent": "s@p", "budget_command": ["true"]}},
        "notify": {"channels": {"ntfy": {"enabled": True, "min_level": "info",
                                         "server": "https://ntfy.test", "topic": "t"}}},
    }))  # fmt: skip
    # The notify area: a channel on, and its credentials file at mode 0600
    # where conftest points the notifier.
    notify_conf = Path(os.environ["RETINUE_NOTIFY_SECRETS"])
    notify_conf.parent.mkdir(parents=True)
    notify_conf.write_text("[ntfy]\n")
    notify_conf.chmod(0o600)
    agent_repo = tmp_path / "agents/planner"
    (agent_repo / ".claude").mkdir(parents=True)
    (agent_repo / ".claude/settings.json").write_text(json.dumps(settings_for(hooks)))
    # The gate and swarm bindings name real agents; each is a gated repo too.
    service_repos = [tmp_path / "agents/warden", tmp_path / "agents/swarm"]
    for repo in service_repos:
        (repo / ".claude").mkdir(parents=True)
        (repo / ".claude/settings.json").write_text(json.dumps(settings_for(hooks)))
    (home / "roster.json").write_text(json.dumps({"agents": {
        "chief@p": {"role": "orchestrator", "home": str(home), "delegable": False},
        "warden@p": {"role": "gate", "home": str(service_repos[0]), "delegable": False},
        "s@p": {"role": "swarm", "home": str(service_repos[1]), "delegable": False},
        "planner@p": {"role": "planner", "home": str(agent_repo), "delegable": True,
                      "phone": True},
    }, "state_files": {}}))  # fmt: skip
    pointer = tmp_path / "pointer"
    pointer.symlink_to(home)
    # The gate's policy, written from this instance as the engine does.
    import gate_policy

    monkeypatch.setenv(gate_policy.policy.POLICY_ENV, str(tmp_path / "gate.json"))
    gate_policy.write(home)
    fake = Fake()
    fake.answers[("loginctl", "show-user", doctor.USER, "--property=Linger")] = (
        0, "Linger=yes")  # fmt: skip
    login(fake, doctor.instance.DEFAULT_CLAUDE_DIR, "me@personal.test")
    # The cutover world: one server unit, active, bound to tailscale, with its
    # orchestrator session recorded by the health task.
    (tmp_path / "units").mkdir(parents=True, exist_ok=True)
    (tmp_path / "units" / doctor.oc_service.UNIT_NAME).write_text(
        "[Service]\nExecStart=/usr/bin/python3 oc_service.py --hostname 192.0.2.9 --port 4096\n"
    )
    fake.answers[("systemctl", "--user", "is-active", doctor.oc_service.UNIT_NAME)] = (
        0,
        "active",
    )
    fake.answers[("tailscale", "ip", "-4")] = (0, "192.0.2.9")
    (tmp_path / "state").mkdir(parents=True, exist_ok=True)
    (tmp_path / "state" / doctor.oc_service.STATE_FILE.name).write_text(
        json.dumps({"ok": True, "session": "ses_a", "title": "chief@p: t"})
    )
    ctx = doctor.make_context(
        pointer=pointer, claude_json=tmp_path / "claude.json",
        unit_dir=tmp_path / "units", run=fake.run, live_sessions=fake.live,
        engine_home=home,  # pretend the instance is the engine: no bin link check
        state_dir=tmp_path / "state",
    )  # fmt: skip
    return {"ctx": ctx, "home": home, "fake": fake, "agent_repo": agent_repo,
            "tmp": tmp_path, "hooks": hooks, "shell_bin": shell_bin,
            "service_repos": service_repos}  # fmt: skip


def by_area(results: list, area: str) -> list:
    return [r for r in results if r.area == area]


def worst(results: list) -> str:
    return doctor.worst_status(results)


# --[ model and output ]------------------------------------------------------


def test_a_missing_gate_policy_is_red(world):
    (world["tmp"] / "gate.json").unlink()
    found = [
        r
        for r in by_area(doctor.run_checks(world["ctx"]), "gate")
        if "policy" in r.evidence
    ]
    assert found and found[0].status == "red" and "missing" in found[0].evidence
    assert "gate_policy.py write" in found[0].fix


def test_a_stale_gate_policy_is_red(world):
    roster = world["home"] / "roster.json"
    roster.write_text(roster.read_text() + "\n")
    found = [
        r
        for r in by_area(doctor.run_checks(world["ctx"]), "gate")
        if "policy" in r.evidence
    ]
    assert found and found[0].status == "red" and "stale" in found[0].evidence


def test_healthy_setup_is_green_and_exits_zero(world):
    results = doctor.run_checks(world["ctx"])
    assert worst(results) == "green", [r for r in results if r.status != "green"]
    assert doctor.exit_code(results) == 0


def test_a_crashing_check_becomes_red_instead_of_crashing_doctor(world, monkeypatch):
    def boom(ctx):
        raise RuntimeError("kaboom")

    monkeypatch.setitem(doctor.CHECKS, "phone", boom)
    results = doctor.run_checks(world["ctx"])
    phone = by_area(results, "phone")
    assert phone[0].status == "red" and "kaboom" in phone[0].evidence
    assert doctor.exit_code(results) == 2


def test_area_filter_runs_only_that_area(world):
    results = doctor.run_checks(world["ctx"], areas=["phone"])
    assert {r.area for r in results} == {"phone"}


def test_agent_filter_keeps_that_agent_and_global_results(world):
    results = doctor.run_checks(world["ctx"], agent="planner@p")
    assert {r.agent for r in results} <= {"planner@p", None}


def test_json_and_health_file_carry_per_agent_status(world):
    roster = json.loads((world["home"] / "roster.json").read_text())
    roster["agents"]["planner@p"]["harness"] = "claude"
    (world["home"] / "roster.json").write_text(json.dumps(roster))
    world["ctx"].loaded = doctor.instance.Instance(world["home"])
    results = doctor.run_checks(world["ctx"])
    data = doctor.to_json(results)
    assert data["status"] == "red"
    assert data["agents"]["planner@p"] == "red"
    doctor.write_health(world["ctx"], data)
    saved = json.loads((world["home"] / "shared-context/health.json").read_text())
    assert saved["agents"]["planner@p"] == "red"


# --[ instance and instructions ]---------------------------------------------


def test_missing_pointer_is_red_and_skips_instance_areas(world, tmp_path):
    ctx = doctor.make_context(pointer=tmp_path / "nowhere", run=world["fake"].run,
                              live_sessions=world["fake"].live)  # fmt: skip
    results = doctor.run_checks(ctx)
    assert by_area(results, "instance")[0].status == "red"
    assert "ln -sfn" in by_area(results, "instance")[0].fix


# --[ mailbox ]-----------------------------------------------------------------


def mailbox_of(world, clock=time.time):
    actors = doctor.mailbox.Actors(world["ctx"].loaded.roster, "chief@p")
    path = world["tmp"] / "state" / doctor.mailbox.MAILBOX_FILE.name
    return doctor.mailbox.Store(path, actors, clock)


def mailbox_results(world):
    return doctor.run_checks(world["ctx"], areas=["mailbox"])


def test_no_mailbox_yet_is_green_and_creates_nothing(world):
    (result,) = mailbox_results(world)
    assert (result.status, result.evidence) == ("green", "no agent mail yet")
    assert not (world["tmp"] / "state" / doctor.mailbox.MAILBOX_FILE.name).exists()


def test_a_quiet_mailbox_is_green(world):
    store = mailbox_of(world)
    store.post({"directory": str(world["agent_repo"]), "to": "chief@p",
                "kind": "blocker", "text": "stuck"})  # fmt: skip
    store.close()
    (result,) = mailbox_results(world)
    assert (result.status, result.evidence) == ("green", "readable, 1 open")


def test_overdue_threads_and_day_old_undelivered_mail_are_amber(world):
    store = mailbox_of(world, clock=lambda: time.time() - 2 * 86400)
    sent = store.post({"directory": str(world["agent_repo"]), "to": "chief@p",
                       "kind": "blocker", "text": "stuck"})  # fmt: skip
    store.close()
    results = mailbox_results(world)
    assert [r.status for r in results] == ["amber", "amber"]
    assert f"t-{sent['thread']}" in results[0].evidence
    assert f"m-{sent['message']}" in results[1].evidence


def test_a_refused_open_is_amber_with_its_reason(world):
    store = mailbox_of(world)
    sent = store.post({"directory": str(world["agent_repo"]), "to": "chief@p",
                       "kind": "blocker", "text": "stuck"})  # fmt: skip
    store.pending({})
    store.open_refused({"message": sent["message"], "reason": "over budget"})
    store.close()
    (result,) = mailbox_results(world)
    assert result.status == "amber"
    assert f"m-{sent['message']} for chief@p: over budget" in result.evidence


def test_a_forgotten_task_request_is_amber_and_untouched(world):
    store = mailbox_of(world, clock=lambda: time.time() - 8 * 86400)
    sent = store.post({"directory": str(world["agent_repo"]), "to": "s@p",
                       "kind": "task-request", "text": "sort the logs"})  # fmt: skip
    store.close()
    results = mailbox_results(world)
    (line,) = [r for r in results if "task-" in r.evidence]
    assert line.status == "amber"
    assert f"task-{sent['task']}" in line.evidence
    assert "s@p" in line.evidence and "8 days" in line.evidence
    store = mailbox_of(world)
    assert store._task_row(sent["task"])["state"] == "requested"
    store.close()


def test_a_task_past_its_deadline_is_amber(world):
    store = mailbox_of(world)
    sent = store.post({"directory": str(world["agent_repo"]), "to": "s@p",
                       "kind": "task-request", "text": "sort the logs",
                       "deadline": time.time() - 60})  # fmt: skip
    store.close()
    (line,) = [r for r in mailbox_results(world) if "task-" in r.evidence]
    assert line.status == "amber" and "past deadline" in line.evidence
    assert f"task-{sent['task']}" in line.evidence


def write_mail_session(world, sid, age):
    path = world["home"] / "shared-context" / "spawned.json"
    path.write_text(json.dumps({sid: {"name": "planner@p: mail t-1", "agent": "planner@p",
                                      "mail_thread": 1, "opened_at": time.time() - age}}))  # fmt: skip


def quiet_store(world):
    store = mailbox_of(world)
    store.post({"directory": str(world["agent_repo"]), "to": "chief@p",
                "kind": "blocker", "text": "stuck"})  # fmt: skip
    store.close()


def test_a_mail_session_idle_over_a_day_is_amber(world):
    quiet_store(world)
    write_mail_session(world, "ses_idle", 2 * 86400)
    world["ctx"].server_sessions = lambda: [
        {"id": "ses_idle", "time": {"updated": (time.time() - 2 * 86400) * 1000}}
    ]
    (result,) = mailbox_results(world)
    assert result.status == "amber" and "ses_idle" in result.evidence
    assert "spawn.py close" in result.fix


def test_a_busy_or_closed_mail_session_is_not_listed(world):
    quiet_store(world)
    write_mail_session(world, "ses_busy", 2 * 86400)
    world["ctx"].server_sessions = lambda: [
        {"id": "ses_busy", "time": {"updated": time.time() * 1000}}
    ]
    assert mailbox_results(world)[0].status == "green"
    world["ctx"].server_sessions = list
    assert mailbox_results(world)[0].status == "green"


def test_mail_sessions_with_the_server_down_are_unknown(world):
    quiet_store(world)
    write_mail_session(world, "ses_x", 2 * 86400)

    def down():
        raise RuntimeError("connection refused")

    world["ctx"].server_sessions = down
    (result,) = mailbox_results(world)
    assert result.status == "amber" and "unknown" in result.evidence


def test_an_unreadable_mailbox_is_red(world):
    path = world["tmp"] / "state" / doctor.mailbox.MAILBOX_FILE.name
    path.write_bytes(b"not a database, " * 64)
    (result,) = mailbox_results(world)
    assert result.status == "red" and "unreadable" in result.evidence


def test_missing_required_prompt_is_red(world):
    (world["home"] / "prompts/dev-task.txt").unlink()
    instance = by_area(doctor.run_checks(world["ctx"]), "instance")
    assert any(r.status == "red" and "dev-task" in r.evidence for r in instance)


def test_external_import_not_approved_is_red(world):
    (world["home"] / "CLAUDE.md").write_text("@~/engine/CLAUDE.md\n")
    world["ctx"].claude_json.write_text(json.dumps({"projects": {
        str(world["home"]): {"hasClaudeMdExternalIncludesApproved": False}}}))  # fmt: skip
    result = by_area(doctor.run_checks(world["ctx"]), "instructions")[0]
    assert result.status == "red" and "approve" in result.fix


def test_external_import_unverifiable_is_amber(world):
    (world["home"] / "CLAUDE.md").write_text("@~/engine/CLAUDE.md\n")
    result = by_area(doctor.run_checks(world["ctx"]), "instructions")[0]
    assert result.status == "amber"


# --[ gate ]------------------------------------------------------------------


def claude_record(world) -> None:
    # The hooks are judged only for a record that still names `claude`.
    world["ctx"].loaded.roster["agents"]["planner@p"]["harness"] = "claude"


def test_repo_without_the_gate_is_red(world):
    claude_record(world)
    (world["agent_repo"] / ".claude/settings.json").write_text("{}")
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    assert gate[0].status == "red" and gate[0].agent == "planner@p"


def test_hook_file_missing_on_disk_is_red(world):
    claude_record(world)
    (world["hooks"] / "record_approval.py").unlink()
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    assert any(r.status == "red" and "record_approval.py" in r.evidence for r in gate)


def test_an_opencode_agent_is_judged_by_the_plugin_not_the_hooks(world):
    world["ctx"].loaded.roster["agents"]["planner@p"]["harness"] = "opencode"
    (world["agent_repo"] / ".claude/settings.json").write_text("{}")
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    per_agent = [result for result in gate if result.agent]
    assert [result.status for result in per_agent] == ["green"]
    assert "plugin" in per_agent[0].evidence


def test_front_end_fence_is_probed(world):
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    fence = [result for result in gate if "front-end" in result.evidence]
    assert [result.status for result in fence] == ["green"]


def test_front_end_fence_open_is_red(world, monkeypatch):
    monkeypatch.syspath_prepend(
        str(Path(doctor.__file__).resolve().parents[1] / "gate")
    )
    import guard_secrets

    monkeypatch.setattr(guard_secrets, "find_secret", lambda event: None)
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    fence = [result for result in gate if "front-end" in result.evidence]
    assert [result.status for result in fence] == ["red"]


def _cards(world):
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    return [result for result in gate if "approval cards" in result.evidence]


def test_approval_cards_off_by_default(world):
    (cards,) = _cards(world)
    assert cards.status == "green" and "off" in cards.evidence


def cards_switch_on(world) -> None:
    # The switch reaches the gate through the policy, as in a real setup.
    import gate_policy

    path = world["home"] / "instance.json"
    data = json.loads(path.read_text())
    data["services"]["gate"]["approval_cards"] = True
    path.write_text(json.dumps(data))
    gate_policy.write(world["home"])


def test_approval_cards_on_count_this_weeks_answers(world, tmp_path, monkeypatch):
    import time

    monkeypatch.syspath_prepend(
        str(Path(doctor.__file__).resolve().parents[1] / "gate")
    )
    import approval_cards

    log = tmp_path / "cards.jsonl"
    now = time.time()
    log.write_text(
        json.dumps({"at": now, "draft": "a" * 12, "outcome": "declined"}) + "\n"
        + json.dumps({"at": now - 30 * 86400, "draft": "b" * 12, "outcome": "expired"}) + "\n"
        + "not json\n"
    )  # fmt: skip
    monkeypatch.setattr(approval_cards, "CARDS_LOG", log)
    cards_switch_on(world)
    (cards,) = _cards(world)
    assert cards.status == "green"
    assert "1 declined" in cards.evidence and "expired" not in cards.evidence


def test_approval_cards_on_with_the_fence_open_is_red(world, monkeypatch):
    monkeypatch.syspath_prepend(
        str(Path(doctor.__file__).resolve().parents[1] / "gate")
    )
    import guard_secrets

    monkeypatch.setattr(guard_secrets, "find_secret", lambda event: None)
    cards_switch_on(world)
    (cards,) = _cards(world)
    assert cards.status == "red" and "keeps them off" in cards.evidence


def _sandbox(world, monkeypatch, on, reason):
    import sandbox

    monkeypatch.setattr(sandbox, "available", lambda: reason)
    if on:
        world["ctx"].loaded.data["services"]["gate"]["headless_sandbox"] = True
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    return [r for r in gate if "sandbox" in r.evidence]


def test_headless_sandbox_off_is_a_green_note(world, monkeypatch):
    (line,) = _sandbox(world, monkeypatch, False, None)
    assert line.status == "green" and "off (bwrap works here)" in line.evidence


def test_headless_sandbox_on_without_bwrap_is_red(world, monkeypatch):
    (line,) = _sandbox(world, monkeypatch, True, "bwrap is not on the PATH")
    assert line.status == "red" and "bwrap is not on the PATH" in line.evidence


def test_headless_sandbox_on_and_usable_is_green(world, monkeypatch):
    (line,) = _sandbox(world, monkeypatch, True, None)
    assert line.status == "green"


def test_every_agent_on_opencode_is_one_green_harness_line(world):
    harness = by_area(doctor.run_checks(world["ctx"], areas=["harness"]), "harness")
    assert [r.status for r in harness] == ["green"]


def test_an_agent_naming_claude_is_red_with_a_fix_that_is_not_safe(world):
    agents = world["ctx"].loaded.roster["agents"]
    agents["planner@p"]["harness"] = "claude"
    agents["chief@p"]["harness"] = "aider"
    harness = by_area(doctor.run_checks(world["ctx"], areas=["harness"]), "harness")
    assert {(r.agent, r.status) for r in harness} == {
        ("planner@p", "red"),
        ("chief@p", "red"),
    }
    planner = next(r for r in harness if r.agent == "planner@p")
    assert "'claude'" in planner.evidence
    assert planner.fix.startswith("edit agents.planner@p in roster.json")
    assert not any(r.fix_safe for r in harness)


TWG_MAP = {
    "sections": [{"entries": [{"path": "jira", "commands": ["get", "create*"]}]}]
}


def scope_twg(world, monkeypatch, binary="/opt/twg"):
    world["ctx"].loaded.data["scoped_clis"] = {"twg": ["p"]}
    monkeypatch.setattr("shutil.which", lambda name: binary)


def test_unscoped_twg_is_not_checked(world):
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    assert not any("twg" in r.evidence for r in gate)


def test_scoped_twg_with_a_map_is_green(world, monkeypatch):
    scope_twg(world, monkeypatch)
    answer = (0, json.dumps(TWG_MAP))
    world["fake"].answers[("/opt/twg", "help-map", "--all", "-o", "json")] = answer
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    found = [r for r in gate if "twg" in r.evidence]
    assert found[0].status == "green" and "1 read of 2" in found[0].evidence


def test_scoped_twg_without_a_map_is_red(world, monkeypatch):
    scope_twg(world, monkeypatch)
    world["fake"].answers[("/opt/twg", "help-map", "--all", "-o", "json")] = (0, "oops")
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    assert any(r.status == "red" and "no usable map" in r.evidence for r in gate)


def test_scoped_twg_not_installed_is_amber(world, monkeypatch):
    scope_twg(world, monkeypatch, binary=None)
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    assert any(r.status == "amber" and "not installed" in r.evidence for r in gate)


# --[ phone ]-----------------------------------------------------------------


def test_an_active_server_is_what_the_phone_reaches(world):
    phone = by_area(doctor.run_checks(world["ctx"], areas=["phone"]), "phone")
    assert phone[0].status == "green" and "phone reaches it" in phone[0].evidence


def test_a_stopped_server_is_red_and_leaves_the_fix_to_the_opencode_area(world):
    world["fake"].answers[OPENCODE_ACTIVE] = (3, "inactive")
    phone = by_area(doctor.run_checks(world["ctx"], areas=["phone"]), "phone")
    red = [r for r in phone if r.status == "red"]
    assert len(red) == 1 and "reaches nothing" in red[0].evidence
    assert red[0].fix_safe is False


def test_enabled_rc_unit_is_red_naming_it(world):
    world["fake"].answers[RC_UNITS] = (
        0,
        (
            "claude-rc-planner-p.service enabled enabled\n"
            "claude-rc-chief-p.service disabled disabled"
        ),
    )
    phone = by_area(doctor.run_checks(world["ctx"], areas=["phone"]), "phone")
    red = [r for r in phone if r.status == "red"]
    assert len(red) == 1 and "claude-rc-planner-p.service" in red[0].evidence
    assert red[0].fix == "systemctl --user disable --now claude-rc-planner-p.service"


def test_lingering_off_is_amber_and_not_safe(world):
    world["fake"].answers[("loginctl", "show-user", doctor.USER,
                           "--property=Linger")] = (0, "Linger=no")  # fmt: skip
    linger = [r for r in by_area(doctor.run_checks(world["ctx"]), "phone")
              if "lingering" in r.evidence]  # fmt: skip
    assert linger[0].status == "amber" and linger[0].fix_safe is False


# --[ schedule and dev tasks ]------------------------------------------------


def test_job_without_timer_is_red_and_orphan_timer_is_amber(world):
    (world["home"] / "shared-context/schedule.json").write_text(
        json.dumps({"jobs": {"brief": {"kind": "brief", "calendar": "daily"}}})
    )
    units = world["ctx"].unit_dir
    units.mkdir(parents=True, exist_ok=True)
    (units / "retinue-job-old.timer").write_text("")
    schedule = by_area(doctor.run_checks(world["ctx"]), "schedule")
    assert any(r.status == "red" and "brief" in r.evidence for r in schedule)
    assert any(r.status == "amber" and "old" in r.evidence for r in schedule)


def test_disabled_timer_gets_a_safe_enable(world):
    (world["home"] / "shared-context/schedule.json").write_text(
        json.dumps({"jobs": {"brief": {"kind": "brief", "calendar": "daily"}}})
    )
    world["ctx"].unit_dir.mkdir(parents=True, exist_ok=True)
    (world["ctx"].unit_dir / "retinue-job-brief.timer").write_text("")
    world["fake"].answers[("systemctl", "--user", "is-enabled",
                           "retinue-job-brief.timer")] = (1, "disabled")  # fmt: skip
    result = by_area(doctor.run_checks(world["ctx"]), "schedule")[0]
    assert result.fix == "systemctl --user enable --now retinue-job-brief.timer"
    assert result.fix_safe is True


def test_dev_task_with_missing_worktree_is_red(world):
    (world["home"] / "shared-context/devtasks.json").write_text(json.dumps({
        "app:feat-x": {"agent": "planner@p", "worktree": str(world["tmp"] / "gone"),
                       "session_id": "s1", "state": "open", "title": "X"}}))  # fmt: skip
    devtasks = by_area(doctor.run_checks(world["ctx"]), "devtasks")
    assert devtasks[0].status == "red" and devtasks[0].agent == "planner@p"


# --[ agents and env ]--------------------------------------------------------


def test_three_failed_delegations_in_a_row_is_amber(world):
    log = world["home"] / "shared-context/delegations"
    log.mkdir(parents=True)
    now = time.time()
    rows = [{"at": now - 60, "agent": "planner@p", "error": None}] + [
        {"at": now - 30, "agent": "planner@p", "error": "error_during_execution"}
    ] * 3
    month = datetime.datetime.now().strftime("%Y-%m")
    (log / f"{month}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    agents = by_area(doctor.run_checks(world["ctx"]), "agents")
    assert (
        agents[0].status == "amber" and "error_during_execution" in agents[0].evidence
    )


def test_a_success_resets_the_failure_streak(world):
    log = world["home"] / "shared-context/delegations"
    log.mkdir(parents=True)
    now = time.time()
    rows = [
        {"at": now - 60 + i, "agent": "planner@p", "error": "x"} for i in range(3)
    ] + [{"at": now, "agent": "planner@p", "error": None}]
    month = datetime.datetime.now().strftime("%Y-%m")
    (log / f"{month}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert all(
        r.status == "green" for r in by_area(doctor.run_checks(world["ctx"]), "agents")
    )


def test_check_stuck_on_unreadable_is_amber(world):
    (world["home"] / "shared-context/schedule.json").write_text(json.dumps({"jobs": {
        "watch": {"kind": "check", "unreadable_streak": 4}}}))  # fmt: skip
    agents = by_area(doctor.run_checks(world["ctx"]), "agents")
    assert any(r.status == "amber" and "watch" in r.evidence for r in agents)


def test_provider_variable_in_systemd_env_is_red(world):
    world["fake"].answers[("systemctl", "--user", "show-environment")] = (
        0, "PATH=/usr/bin\nANTHROPIC_BASE_URL=http://x\n")  # fmt: skip
    env = by_area(doctor.run_checks(world["ctx"]), "env")
    assert env[0].status == "red" and "ANTHROPIC_BASE_URL" in env[0].evidence
    assert env[0].fix_safe is False


# --[ accounts ]-------------------------------------------------------------


def with_corp_org(world, corp_dir: Path) -> None:
    path = world["home"] / "instance.json"
    data = json.loads(path.read_text())
    data["orgs"]["acme"] = {"claude_config_dir": str(corp_dir)}
    path.write_text(json.dumps(data))
    world["ctx"] = doctor.make_context(
        pointer=world["ctx"].pointer, claude_json=world["ctx"].claude_json,
        unit_dir=world["ctx"].unit_dir, run=world["fake"].run,
        live_sessions=world["fake"].live, engine_home=world["home"],
        state_dir=world["ctx"].state_dir,
    )  # fmt: skip


def test_two_directories_on_different_accounts_are_green_and_named(world, tmp_path):
    corp = tmp_path / "corp"
    with_corp_org(world, corp)
    login(world["fake"], corp, "me@corp.test")
    accounts = by_area(doctor.run_checks(world["ctx"]), "accounts")
    assert [r.status for r in accounts] == ["green"]
    assert "me@personal.test" in accounts[0].evidence
    assert "me@corp.test" in accounts[0].evidence


def test_a_team_login_without_email_counts_as_logged_in(world, tmp_path):
    corp = tmp_path / "corp"
    with_corp_org(world, corp)
    login(world["fake"], corp, None, plan="team")
    accounts = by_area(doctor.run_checks(world["ctx"]), "accounts")
    assert accounts[0].status == "green" and "team login" in accounts[0].evidence


def test_both_directories_on_the_same_account_is_red_and_names_both(world, tmp_path):
    corp = tmp_path / "corp"
    with_corp_org(world, corp)
    login(world["fake"], corp, "me@personal.test")
    accounts = by_area(doctor.run_checks(world["ctx"]), "accounts")
    assert accounts[0].status == "red"
    assert str(corp) in accounts[0].evidence
    assert str(doctor.instance.DEFAULT_CLAUDE_DIR) in accounts[0].evidence


def test_a_logged_out_directory_is_red_with_the_login_fix(world, tmp_path):
    corp = tmp_path / "corp"
    with_corp_org(world, corp)
    login(world["fake"], corp, None)
    accounts = by_area(doctor.run_checks(world["ctx"]), "accounts")
    assert accounts[0].status == "red"
    assert f"CLAUDE_CONFIG_DIR={corp} claude auth login" in accounts[0].fix


def test_unreadable_login_status_is_red_not_a_crash(world):
    world["fake"].answers.clear()
    accounts = by_area(doctor.run_checks(world["ctx"]), "accounts")
    assert accounts[0].status == "red"


# --[ deep ]------------------------------------------------------------------


def guard_script(path: Path, denies: bool) -> None:
    body = ('print(\'{"hookSpecificOutput": {"permissionDecision": "deny"}}\')'
            if denies else "pass")  # fmt: skip
    path.write_text(f"import sys\nsys.stdin.read()\n{body}\n")


def deep(world, monkeypatch, answers=None) -> list:
    answers = answers or {}
    world["ctx"].delegate = lambda agent, prompt: answers.get(agent, "[x] ...\nPONG")
    return by_area(doctor.run_checks(world["ctx"], deep=True), "deep")


def test_deep_gate_probe_expects_a_deny_from_each_repo_hook(world, monkeypatch):
    guard_script(world["hooks"] / "guard_secrets.py", denies=True)
    results = deep(world, monkeypatch)
    probe = [r for r in results if "secret-path probe" in r.evidence]
    assert probe and probe[0].status == "green"


def test_deep_gate_probe_that_allows_is_red(world, monkeypatch):
    guard_script(world["hooks"] / "guard_secrets.py", denies=False)
    probe = [r for r in deep(world, monkeypatch) if "secret-path probe" in r.evidence]
    assert probe[0].status == "red" and probe[0].agent == "planner@p"


def test_deep_prompt_with_a_bad_placeholder_is_red(world, monkeypatch):
    guard_script(world["hooks"] / "guard_secrets.py", denies=True)
    (world["home"] / "prompts/check.txt").write_text("cost is $ 5 and $title\n")
    bad = [r for r in deep(world, monkeypatch) if "check.txt" in r.evidence]
    assert bad[0].status == "red"


def test_deep_pong_failure_is_red(world, monkeypatch):
    guard_script(world["hooks"] / "guard_secrets.py", denies=True)
    results = deep(world, monkeypatch, {"planner@p": "[x] ...\nI can't"})
    pong = [r for r in results if r.agent == "planner@p" and "PONG" in r.evidence]
    assert pong[0].status == "red"


def test_deep_is_skipped_unless_asked(world):
    results = doctor.run_checks(world["ctx"])
    assert not by_area(results, "deep")


def test_external_write_hook_that_skips_bash_is_red(world):
    claude_record(world)
    settings_path = world["agent_repo"] / ".claude/settings.json"
    hooks = world["hooks"]
    settings_path.write_text(json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command",
                                    "command": f'python3 "{hooks / "guard_secrets.py"}"'}]},
        {"matcher": "mcp__.*", "hooks": [{"type": "command",
         "command": f'python3 "{hooks / "guard_external_writes.py"}"'}]},
        {"matcher": "Write|Bash", "hooks": [{"type": "command",
         "command": f'python3 "{hooks / "guard_write_grants.py"}"'}]},
    ], "UserPromptSubmit": [{"hooks": [{"type": "command",
        "command": f'python3 "{hooks / "record_approval.py"}"'}]}]}}))  # fmt: skip
    gate = by_area(doctor.run_checks(world["ctx"]), "gate")
    assert any(r.status == "red" and "Bash" in r.evidence for r in gate)


def test_pong_stopped_by_the_usage_limit_is_amber_not_a_broken_setup(
    world, monkeypatch
):
    guard_script(world["hooks"] / "guard_secrets.py", denies=True)
    world["ctx"].delegate = lambda agent, prompt: (_ for _ in ()).throw(RuntimeError(
        "x failed (success): You've hit your individual spend limit · your session "
        "limit resets 8pm (America/Lima)"))  # fmt: skip
    pong = [r for r in by_area(doctor.run_checks(world["ctx"], deep=True), "deep")
            if r.agent == "planner@p" and "PONG" in r.evidence]  # fmt: skip
    assert pong[0].status == "amber"
    assert "usage limit" in pong[0].evidence and "resets 8pm" in pong[0].evidence


# --[ cast ]------------------------------------------------------------------

CARD = """# {name}
Epithet.

## Lore
x
## Voice
x
## Greets
x
## Refuses
x
## Reports
x
## Sigil
glyph: *
"""


def with_cast(world, roles=("orchestrator", "planner", "gate", "swarm")) -> Path:
    folder = world["tmp"] / "casts/office"
    folder.mkdir(parents=True)
    for role in roles:
        (folder / f"{role}.md").write_text(CARD.format(name=role.title()))
    data = json.loads((world["home"] / "instance.json").read_text())
    data["cast"] = str(folder)
    (world["home"] / "instance.json").write_text(json.dumps(data))
    return folder


def cast_results(world) -> list:
    ctx = doctor.make_context(
        pointer=world["ctx"].pointer, claude_json=world["ctx"].claude_json,
        unit_dir=world["ctx"].unit_dir, run=world["fake"].run,
        live_sessions=world["fake"].live, engine_home=world["home"],
        state_dir=world["ctx"].state_dir,
    )  # fmt: skip
    return by_area(doctor.run_checks(ctx, areas=["cast"]), "cast")


def test_no_cast_is_green_and_says_so(world):
    results = cast_results(world)
    assert [r.status for r in results] == ["green"]
    assert "no cast" in results[0].evidence


def test_complete_cast_is_green(world):
    with_cast(world)
    results = cast_results(world)
    assert worst(results) == "green", results


def test_missing_cast_folder_is_red(world):
    folder = with_cast(world)
    for card in folder.iterdir():
        card.unlink()
    folder.rmdir()
    results = cast_results(world)
    assert worst(results) == "red"
    assert str(folder) in results[0].evidence


def test_role_without_a_card_is_red_naming_cast_and_role(world):
    with_cast(world, roles=("orchestrator", "gate", "swarm"))
    red = [r for r in cast_results(world) if r.status == "red"]
    assert len(red) == 1
    assert "office" in red[0].evidence and "planner" in red[0].evidence


def test_developer_roles_need_no_card(world):
    with_cast(world)
    roster = json.loads((world["home"] / "roster.json").read_text())
    roster["agents"]["app@p"] = {"role": "developer", "home": str(world["tmp"])}
    (world["home"] / "roster.json").write_text(json.dumps(roster))
    assert worst(cast_results(world)) == "green"


def test_a_gated_repo_without_a_session_start_hook_is_not_reported(world):
    # The persona comes from the gate's OpenCode plugin, not a Claude
    # SessionStart hook in the repo's settings.
    with_cast(world)
    results = cast_results(world)
    assert worst(results) == "green", results
    assert all(r.agent is None for r in results)


# --[ pets ]------------------------------------------------------------------

PULSE_ACTIVE = ("systemctl", "--user", "is-active", "retinue-pets-pulse.service")
PULSE_HEALTH = ("curl", "-s", "-m", "2", "http://127.0.0.1:47811/health")


def pets_results(world) -> list:
    return by_area(doctor.run_checks(world["ctx"], areas=["pets"]), "pets")


def with_pulse_unit(world) -> None:
    units = world["ctx"].unit_dir
    units.mkdir(parents=True, exist_ok=True)
    (units / "retinue-pets-pulse.service").write_text("[Unit]\n")


def write_annotations(world, age: float = 0.0, ttl: float = 1800) -> None:
    state = world["ctx"].state_dir
    state.mkdir(parents=True, exist_ok=True)
    doc = {"contract": "annotations", "version": 1,
           "written_at": time.time() - age, "ttl": ttl}  # fmt: skip
    (state / "annotations.json").write_text(json.dumps(doc))


def test_pets_not_installed_is_green_and_says_so(world):
    results = pets_results(world)
    assert [r.status for r in results] == ["green"]
    assert "not installed" in results[0].evidence


def test_running_pulse_that_answers_is_green(world):
    with_pulse_unit(world)
    write_annotations(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (0, '{"version": 1, "ok": true, "at": 1}')
    assert worst(pets_results(world)) == "green"


def test_healthy_pulse_names_its_contract_version(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (0, '{"version": 1, "ok": true, "at": 1}')
    result = pets_results(world)[0]
    assert result.status == "green"
    assert "contract version 1" in result.evidence


def test_pulse_without_a_contract_version_is_amber_with_a_safe_restart(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (0, '{"ok": true, "at": 1, "cpu": 0.01}')
    result = pets_results(world)[0]
    assert result.status == "amber"
    assert "no contract version" in result.evidence
    assert result.fix == "systemctl --user restart retinue-pets-pulse.service"
    assert result.fix_safe is True


def test_healthy_pulse_with_no_overlay_repo_is_green(world, tmp_path, monkeypatch):
    # The doctor never looks for the overlay: an empty home has no overlay repo.
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    with_pulse_unit(world)
    write_annotations(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (0, '{"version": 1, "ok": true, "at": 1}')
    results = pets_results(world)
    assert [r.status for r in results] == ["green"]
    assert "overlay" not in results[0].evidence


def test_stopped_pulse_is_amber_with_a_safe_restart(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (3, "inactive")
    result = pets_results(world)[0]
    assert result.status == "amber"
    assert result.fix == "systemctl --user restart retinue-pets-pulse.service"
    assert result.fix_safe is True


def test_pulse_with_a_broken_opencode_source_is_amber(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (
        0,
        (
            '{"version": 1, "ok": true, "at": 1, "opencode": '
            '{"error": "server read failed: URLError"}}'
        ),
    )
    result = pets_results(world)[0]
    assert result.status == "amber"
    assert "URLError" in result.evidence


def test_pulse_with_an_estimated_opencode_state_is_amber_and_names_the_route(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (
        0,
        (
            '{"version": 1, "ok": true, "at": 1, "opencode": {"error": "estimated state: '
            '/api/session/active is missing"}}'
        ),
    )
    result = pets_results(world)[0]
    assert result.status == "amber"
    assert "/api/session/active" in result.evidence
    assert result.fix_safe is True


def test_active_pulse_that_does_not_answer_is_amber(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (28, "")
    assert pets_results(world)[0].status == "amber"


def write_grants(world, records):
    (world["home"] / "grants.json").write_text(json.dumps({"grants": records}))


def test_grant_on_a_missing_path_is_amber(world):
    write_grants(world, [{"id": "g", "agent": "planner@p",
                          "path": str(world["tmp"] / "gone"), "added": "x"}])  # fmt: skip
    (result,) = doctor.check_grants(world["ctx"])
    assert result.status == doctor.AMBER
    assert "is gone" in result.evidence


def test_grant_with_an_interpreter_is_amber(world):
    roster = json.loads((world["home"] / "roster.json").read_text())
    roster["agents"]["planner@p"]["allowed_tools"] = ["Read", "Bash(python3:*)"]
    (world["home"] / "roster.json").write_text(json.dumps(roster))
    write_grants(world, [{"id": "g", "agent": "planner@p",
                          "path": str(world["tmp"]), "added": "x"}])  # fmt: skip
    ctx = doctor.make_context(pointer=world["ctx"].pointer, run=world["fake"].run)
    (result,) = doctor.check_grants(ctx)
    assert result.status == doctor.AMBER
    assert "Bash(python3:*)" in result.evidence


def test_an_accepted_interpreter_grant_is_green_and_says_so(world):
    roster = json.loads((world["home"] / "roster.json").read_text())
    roster["agents"]["planner@p"]["allowed_tools"] = ["Read", "Bash(python3:*)"]
    (world["home"] / "roster.json").write_text(json.dumps(roster))
    write_grants(world, [{"id": "g", "agent": "planner@p", "path": str(world["tmp"]),
                          "added": "x", "accepted": "operator, 2026-11-15"}])  # fmt: skip
    ctx = doctor.make_context(pointer=world["ctx"].pointer, run=world["fake"].run)
    (result,) = doctor.check_grants(ctx)
    assert result.status == doctor.GREEN
    assert "accepted (operator, 2026-11-15)" in result.evidence


def test_grant_with_named_scripts_only_is_green(world):
    write_grants(world, [{"id": "g", "agent": "planner@p",
                          "path": str(world["tmp"]), "added": "x"}])  # fmt: skip
    (result,) = doctor.check_grants(world["ctx"])
    assert result.status == doctor.GREEN


def test_unreadable_grants_file_is_red(world):
    (world["home"] / "grants.json").write_text("{nope")
    (result,) = doctor.check_grants(world["ctx"])
    assert result.status == doctor.RED


def test_routine_stuck_on_unreadable_is_amber_and_names_its_agent(world):
    (world["home"] / "shared-context/schedule.json").write_text(json.dumps({"jobs": {
        "weekly": {"kind": "routine", "agent": "planner@p",
                   "unreadable_streak": 3}}}))  # fmt: skip
    (result,) = [r for r in doctor.check_agents(world["ctx"]) if "weekly" in r.evidence]
    assert result.status == doctor.AMBER
    assert result.agent == "planner@p"
    assert result.evidence.startswith("routine weekly")


def with_instance_source(world, roles=(), skills=(), overrides=()):
    """Roles and skills in the instance itself (world home); ctx reloaded."""
    folder = world["home"]
    for role in roles:
        (folder / "roles" / role).mkdir(parents=True)
        (folder / "roles" / role / "role.json").write_text("{}")
        (folder / "roles" / role / "role.md").write_text(f"# {role}\n")
    for skill in skills:
        (folder / "skills" / skill).mkdir(parents=True)
        (folder / "skills" / skill / "SKILL.md").write_text("x\n")
    set_instance(world, overrides=list(overrides))
    return folder


def set_instance(world, **keys):
    path = world["home"] / "instance.json"
    data = json.loads(path.read_text())
    data.update(keys)
    path.write_text(json.dumps(data))
    try:
        loaded = instance.Instance(world["home"])
    except instance.InstanceError:
        loaded = None
    world["ctx"] = dataclasses.replace(world["ctx"], loaded=loaded)


def add_skills(world, agent_id, names):
    roster = json.loads((world["home"] / "roster.json").read_text())
    roster["agents"][agent_id]["skills"] = names
    (world["home"] / "roster.json").write_text(json.dumps(roster))


def test_missing_skill_link_is_amber_with_a_safe_fix(world):
    import link_skills

    add_skills(world, "planner@p", ["learn"])
    set_instance(world)
    (result,) = doctor.check_skills(world["ctx"])
    assert result.status == doctor.AMBER
    assert result.fix_safe
    assert "link_skills.py --agent planner@p" in result.fix
    sources = world["ctx"].loaded.skill_sources()
    link_skills.link_agent(world["agent_repo"], {"learn": sources["learn"].folder}, [])
    (result,) = doctor.check_skills(world["ctx"])
    assert result.status == doctor.GREEN


def test_link_still_on_the_engine_copy_is_amber_with_a_safe_fix(world):
    import link_skills

    add_skills(world, "planner@p", ["learn"])
    mine = with_instance_source(world, skills=["learn"], overrides=["skill:learn"])
    engine_copy = instance.ENGINE_HOME / "skills/learn"
    link_skills.link_agent(world["agent_repo"], {"learn": engine_copy}, [])
    (result,) = doctor.check_skills(world["ctx"])
    assert result.status == doctor.AMBER
    assert "learn: points elsewhere" in result.evidence
    assert result.fix_safe
    assert result.fix == "python3 bin/link_skills.py --agent planner@p"
    roots = world["ctx"].loaded.skill_roots()
    link_skills.link_agent(world["agent_repo"], {"learn": mine / "skills/learn"}, roots)
    (result,) = doctor.check_skills(world["ctx"])
    assert result.status == doctor.GREEN


def test_link_no_listed_skill_wants_is_amber_and_not_safe(world, tmp_path):
    # A dropped skill still linked from a known source, and a broken link.
    engine_copy = instance.ENGINE_HOME / "skills/learn"
    gone = tmp_path / "gone/skills/expenses"
    skills = world["agent_repo"] / ".claude/skills"
    skills.mkdir(parents=True)
    (skills / "learn").symlink_to(engine_copy)
    (skills / "expenses").symlink_to(gone)
    (skills / "own").mkdir()  # a real folder is the agent's own: not reported
    set_instance(world)
    results = doctor.check_skills(world["ctx"])
    stale = [r for r in results if r.status == doctor.AMBER]
    assert [r.agent for r in stale] == ["planner@p", "planner@p"]
    assert "expenses" in stale[0].evidence and str(gone) in stale[0].evidence
    assert "learn" in stale[1].evidence
    assert not any(r.fix_safe for r in stale)


def test_link_into_another_repos_skills_is_not_reported(world, tmp_path):
    # An org's onboarding links its shared skills: not retinue's to judge.
    shared = tmp_path / "org/shared-context/skills/consult-docs"
    shared.mkdir(parents=True)
    skills = world["agent_repo"] / ".claude/skills"
    skills.mkdir(parents=True)
    (skills / "consult-docs").symlink_to(shared)
    set_instance(world)
    assert all(r.status == doctor.GREEN for r in doctor.check_skills(world["ctx"]))


# --[ overrides and retired packs ]---------------------------------------------


def overrides_results(world) -> list:
    return by_area(doctor.run_checks(world["ctx"], areas=["overrides"]), "overrides")


def test_no_overrides_is_green(world):
    (result,) = overrides_results(world)
    assert result.status == doctor.GREEN


def test_stale_override_is_amber_and_not_safe(world):
    with_instance_source(world, skills=["invoices"], overrides=["skill:invoices"])
    (result,) = overrides_results(world)
    assert result.status == doctor.AMBER
    assert "skill:invoices" in result.evidence
    assert result.fix == "remove `skill:invoices` from `overrides` in instance.json"
    assert not result.fix_safe


def test_live_override_is_green(world):
    with_instance_source(world, skills=["learn"], overrides=["skill:learn"])
    (result,) = overrides_results(world)
    assert result.status == doctor.GREEN


def test_a_packs_key_is_red_in_the_instance_area_naming_the_change(world):
    set_instance(world, packs=[])
    assert world["ctx"].loaded is None  # the instance itself refuses to load
    with pytest.raises(instance.InstanceError) as refused:
        instance.Instance(world["home"])
    world["ctx"] = dataclasses.replace(world["ctx"], problem=str(refused.value))
    red = [r for r in doctor.run_checks(world["ctx"]) if r.status == doctor.RED]
    assert [r.area for r in red] == ["instance"]
    assert "dissolve-packs" in red[0].evidence
    assert "packs" not in doctor.CHECKS


# --[ learn ]-------------------------------------------------------------------


def learn_results(world) -> list:
    return [r for r in by_area(doctor.run_checks(world["ctx"]), "learn")
            if r.agent == "planner@p"]  # fmt: skip


def install_learned(world, lines: int = 3, imported: bool = True) -> Path:
    repo = world["agent_repo"]
    (repo / "LEARNED.md").write_text("# Learned\n" + "- x\n" * lines)
    (repo / "CLAUDE.md").write_text(
        "# rules\n" + ("\n@LEARNED.md\n" if imported else "")
    )
    link = repo / ".claude/skills/learn"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(doctor.instance.ENGINE_HOME / "skills/learn")
    return repo


def test_repo_without_learned_lines_is_not_part_of_learn(world):
    assert learn_results(world) == []


def test_healthy_learn_repo_is_green(world):
    install_learned(world)
    [result] = learn_results(world)
    assert result.status == "green"


def test_learned_file_nobody_loads_is_amber_with_the_install_fix(world):
    repo = install_learned(world, imported=False)
    [result] = learn_results(world)
    assert result.status == "amber"
    assert result.fix == f"python3 bin/learn.py install {repo}"


def test_broken_skill_link_is_red(world):
    repo = install_learned(world)
    link = repo / ".claude/skills/learn"
    link.unlink()
    link.symlink_to(world["tmp"] / "gone")
    [result] = learn_results(world)
    assert result.status == "red" and "learn" in result.evidence


def test_learned_file_over_forty_lines_is_amber_with_the_review_fix(world):
    install_learned(world, lines=41)
    [result] = learn_results(world)
    assert result.status == "amber" and result.fix == "review learnings"


def test_learn_branch_unreviewed_for_two_weeks_is_amber(world):
    repo = install_learned(world)
    old = int(time.time()) - 20 * 86400
    world["fake"].answers[(
        "git", "-C", str(repo), "branch", "--list", "learn-*",
        "--format=%(refname:short) %(committerdate:unix)",
    )] = (0, f"learn-20261001 {old}")  # fmt: skip
    [result] = learn_results(world)
    assert result.status == "amber" and "learn-20261001" in result.evidence
    assert result.fix == "review learnings"


def test_fresh_learn_branch_is_still_green(world):
    repo = install_learned(world)
    world["fake"].answers[(
        "git", "-C", str(repo), "branch", "--list", "learn-*",
        "--format=%(refname:short) %(committerdate:unix)",
    )] = (0, f"learn-20261022 {int(time.time()) - 86400}")  # fmt: skip
    [result] = learn_results(world)
    assert result.status == "green"


# --[ role text imports ]-----------------------------------------------------


def with_finance_repo(world, claude_md: str) -> Path:
    home = world["tmp"] / "agents/finance"
    home.mkdir(parents=True)
    (home / "CLAUDE.md").write_text(claude_md)
    # The context loaded the roster at build time: add the agent there.
    world["ctx"].loaded.roster["agents"]["finance@p"] = {
        "role": "finance",
        "home": str(home),
        "org": "p",
    }
    return home


def test_agent_missing_its_role_text_import_is_red_with_the_fix(world):
    home = with_finance_repo(world, "# Finance\n")
    red = [
        r for r in doctor.run_checks(world["ctx"], areas=["agents"])
        if r.status == doctor.RED
    ]  # fmt: skip
    assert [r.agent for r in red] == ["finance@p"]
    assert "role.md" in red[0].fix
    assert str(home / "CLAUDE.md") in red[0].fix


def test_agent_importing_its_role_text_is_not_red(world):
    role_text = Path(instance.ENGINE_HOME) / "roles/finance/role.md"
    with_finance_repo(world, f"# Finance\n\n@{role_text}\n")
    red = [
        r for r in doctor.run_checks(world["ctx"], areas=["agents"])
        if r.status == doctor.RED
    ]  # fmt: skip
    assert red == []


def test_import_still_on_the_engine_copy_is_red_with_the_instance_line(world):
    engine_text = Path(instance.ENGINE_HOME) / "roles/finance/role.md"
    mine = with_instance_source(world, roles=["finance"], overrides=["role:finance"])
    with_finance_repo(world, f"# Finance\n\n@{engine_text}\n")
    red = [
        r for r in doctor.run_checks(world["ctx"], areas=["agents"])
        if r.status == doctor.RED
    ]  # fmt: skip
    assert [r.agent for r in red] == ["finance@p"]
    assert "instance" in red[0].evidence
    assert f"@{mine / 'roles/finance/role.md'}" in red[0].fix
    assert f"`@{engine_text}`" in red[0].fix


def adopt_engine(world) -> Path:
    # release.json adopting an engine whose current exists; returns current.
    opt = world["tmp"] / "opt"
    (opt / "engine/0.2.0").mkdir(parents=True)
    (opt / "engine/current").symlink_to("0.2.0")
    (world["home"] / "release.json").write_text(json.dumps({"opt": str(opt), "products": {
        "engine": {"version": "0.2.0", "commit": "c" * 40, "dev": None},
    }}))  # fmt: skip
    return opt / "engine/current"


def test_engine_role_text_imported_through_current_is_not_red(world):
    # D7: an adopted engine's role text is imported through current.
    current = adopt_engine(world)
    with_finance_repo(world, f"# Finance\n\n@{current / 'roles/finance/role.md'}\n")
    red = [
        r for r in doctor.run_checks(world["ctx"], areas=["agents"])
        if r.status == doctor.RED
    ]  # fmt: skip
    assert red == []


def test_engine_role_text_from_the_checkout_is_red_once_adopted(world):
    current = adopt_engine(world)
    checkout = Path(instance.ENGINE_HOME) / "roles/finance/role.md"
    with_finance_repo(world, f"# Finance\n\n@{checkout}\n")
    red = [
        r for r in doctor.run_checks(world["ctx"], areas=["agents"])
        if r.status == doctor.RED
    ]  # fmt: skip
    assert [r.agent for r in red] == ["finance@p"]
    assert f"@{current / 'roles/finance/role.md'}" in red[0].fix


def test_own_role_text_imported_relative_to_the_repo_is_not_red(world):
    import roles

    home = world["tmp"] / "agents/admin"
    home.mkdir(parents=True)
    (home / "ROLE.md").write_text("# Admin\n")
    (home / "CLAUDE.md").write_text("# Admin\n\n@ROLE.md\n")
    world["ctx"].loaded.catalog["admin"] = roles.Role(
        name="admin", source="agent:admin", folder=home, persona=True,
        role_md=home / "ROLE.md",
    )  # fmt: skip
    world["ctx"].loaded.roster["agents"]["admin@p"] = {
        "role": "admin", "home": str(home), "org": "p",
    }  # fmt: skip
    red = [
        r for r in doctor.run_checks(world["ctx"], areas=["agents"])
        if r.status == doctor.RED
    ]  # fmt: skip
    assert red == []
    (home / "CLAUDE.md").write_text("# Admin\n")
    [red] = [
        r for r in doctor.run_checks(world["ctx"], areas=["agents"])
        if r.status == doctor.RED
    ]  # fmt: skip
    assert "`@ROLE.md`" in red.fix


# --[ characterization: claude argv ]-----------------------------------------
#
# Pins the exact command lines doctor hands to system_run. Argv drift must
# fail here, not read as "logged out" through the Fake's silent default.


def test_claude_sessions_runs_agents_json(monkeypatch):
    calls = []

    def recorder(command: list) -> tuple:
        calls.append(command)
        return 0, "[]"

    monkeypatch.setattr(doctor, "system_run", recorder)
    # same path as doctor.CLAUDE_BIN, written out here on purpose
    expected = [str(Path.home() / ".local/bin/claude"), "agents", "--json"]
    doctor.claude_sessions()
    assert calls == [expected]


def test_auth_check_runs_exactly_one_command(world, monkeypatch):
    calls = []

    def recorder(command: list) -> tuple:
        calls.append(list(command))
        return 0, json.dumps({"loggedIn": True, "email": "me@personal.test"})

    monkeypatch.setattr(doctor, "system_run", recorder)
    ctx = doctor.make_context(
        pointer=world["tmp"] / "pointer", claude_json=world["tmp"] / "claude.json",
        unit_dir=world["tmp"] / "units", run=lambda c: doctor.system_run(c),
        live_sessions=world["fake"].live, engine_home=world["home"],
    )  # fmt: skip
    doctor.check_accounts(ctx)
    config_dir = doctor.instance.DEFAULT_CLAUDE_DIR
    assert calls == [
        ["env", f"CLAUDE_CONFIG_DIR={config_dir}", str(doctor.CLAUDE_BIN),
         "auth", "status"],
    ]  # fmt: skip


# --[ providers ]-------------------------------------------------------------


def with_providers(world, roster_extra: dict, agent_extra: dict | None = None) -> None:
    # Adds org acme to the instance, merges roster_extra into the roster and
    # rewrites the planner@p record with agent_extra, then rebuilds the ctx.
    inst_path = world["home"] / "instance.json"
    inst = json.loads(inst_path.read_text())
    inst["orgs"]["acme"] = {}
    inst_path.write_text(json.dumps(inst))
    roster_path = world["home"] / "roster.json"
    roster = json.loads(roster_path.read_text())
    roster.update(roster_extra)
    roster["agents"]["planner@p"].update(agent_extra or {})
    roster_path.write_text(json.dumps(roster))
    world["ctx"] = doctor.make_context(
        pointer=world["ctx"].pointer, claude_json=world["ctx"].claude_json,
        unit_dir=world["ctx"].unit_dir, run=world["fake"].run,
        live_sessions=world["fake"].live, engine_home=world["home"],
        state_dir=world["ctx"].state_dir,
    )  # fmt: skip


def providers_results(world) -> list:
    return by_area(doctor.run_checks(world["ctx"], areas=["providers"]), "providers")


def test_providers_check_is_registered_after_accounts():
    areas = list(doctor.CHECKS)
    assert doctor.CHECKS["providers"] is doctor.check_providers
    assert areas.index("providers") == areas.index("accounts") + 1


def test_roster_following_the_policy_is_green_and_prints_the_matrix(world):
    with_providers(
        world,
        {"org_providers": {"acme": ["deepseek", "subscription"]}},
        {"provider": "deepseek", "org": "acme"},
    )
    results = providers_results(world)
    assert [r.status for r in results] == ["green"]
    assert "acme:" in results[0].evidence
    assert "deepseek (deepseek)" in results[0].evidence
    assert "subscription (claude-agent)" in results[0].evidence


def test_roster_without_provider_lists_is_green(world):
    results = providers_results(world)
    assert [r.status for r in results] == ["green"]
    assert "no orgs listed" in results[0].evidence


def test_agent_on_a_provider_outside_its_org_list_is_red(world):
    with_providers(
        world,
        {"org_providers": {"acme": ["subscription", "free"]}},
        {"provider": "deepseek", "org": "acme"},
    )
    results = providers_results(world)
    assert [r.status for r in results] == ["red"]
    assert "planner@p" in results[0].evidence
    assert "deepseek" in results[0].evidence
    assert results[0].fix


def test_org_without_a_list_is_red(world):
    with_providers(world, {})
    results = providers_results(world)
    assert [r.status for r in results] == ["red"]
    assert "acme" in results[0].evidence
    assert "provider list" in results[0].evidence


def test_a_list_naming_an_unknown_provider_is_red(world):
    with_providers(
        world,
        {"org_providers": {"acme": ["subscription", "gemini"]}},
        {"provider": "subscription", "org": "acme"},
    )
    results = providers_results(world)
    assert [r.status for r in results] == ["red"]
    assert "gemini" in results[0].evidence
    assert "OpenCode" in results[0].evidence


def test_each_problem_gets_its_own_red_result(world):
    with_providers(
        world,
        {"org_providers": {"acme": ["subscription", "gemini"]}},
        {"provider": "deepseek", "org": "acme"},
    )
    results = providers_results(world)
    assert len(results) == 2
    assert {r.status for r in results} == {"red"}
    assert all(r.fix for r in results)


# --[ instructions: generated AGENTS.md mirror ]------------------------------


def mirror_results(world) -> list:
    return [r for r in by_area(doctor.run_checks(world["ctx"]), "instructions")
            if "AGENTS.md" in r.evidence]  # fmt: skip


def put_mirror(world, claude_text: str, mirror_text: str | None) -> Path:
    import agents_md

    repo = world["agent_repo"]
    (repo / "CLAUDE.md").write_text(claude_text)
    if mirror_text is None:
        mirror_text = agents_md.render_mirror(repo / "CLAUDE.md")
    (repo / "AGENTS.md").write_text(mirror_text)
    return repo


def test_stale_generated_mirror_is_amber_with_regenerate_command(world):
    repo = put_mirror(world, "old\n", None)
    (repo / "CLAUDE.md").write_text("new\n")
    found = mirror_results(world)
    assert len(found) == 1
    assert found[0].status == "amber" and found[0].agent == "planner@p"
    assert found[0].fix == (
        f"python3 bin/agents_md.py {repo}/CLAUDE.md -o {repo}/AGENTS.md"
    )


def test_fresh_generated_mirror_reports_nothing(world):
    put_mirror(world, "same\n", None)
    assert mirror_results(world) == []


def test_absent_mirror_reports_nothing(world):
    (world["agent_repo"] / "CLAUDE.md").write_text("x\n")
    assert mirror_results(world) == []


def test_hand_written_agents_md_reports_nothing(world):
    put_mirror(world, "x\n", "hand written, not generated\n")
    assert mirror_results(world) == []


def test_agents_md_without_claude_md_reports_nothing(world):
    import agents_md

    (world["agent_repo"] / "AGENTS.md").write_text(agents_md.GENERATED_MARKER + "\n")
    assert mirror_results(world) == []


def test_flatten_error_is_a_warning_naming_the_file(world):
    repo = put_mirror(world, "ok\n", None)
    (repo / "CLAUDE.md").write_text("@gone.md\n")
    found = mirror_results(world)
    assert len(found) == 1 and found[0].status == "amber"
    assert (
        "gone.md" in found[0].evidence and str(repo / "CLAUDE.md") in found[0].evidence
    )


# --[ instructions: budget and cards ]------------------------------------------


def budget_results(world) -> list:
    found = by_area(doctor.run_checks(world["ctx"], areas=["instructions"]),
                    "instructions")  # fmt: skip
    return [r for r in found if "budget" in r.evidence or "bytes" in r.evidence]


def card_results(world) -> list:
    found = by_area(doctor.run_checks(world["ctx"], areas=["instructions"]),
                    "instructions")  # fmt: skip
    return [r for r in found if "card" in r.evidence]


def set_budget(world, max_bytes) -> None:
    world["ctx"].loaded.data["instructions"] = {"max_bytes": max_bytes}


def test_no_budget_reports_nothing(world):
    (world["home"] / "CLAUDE.md").write_text("x" * 50 + "\n")
    assert budget_results(world) == []


def test_instructions_within_budget_are_green_with_the_size(world):
    (world["home"] / "CLAUDE.md").write_text("abcd\n")
    set_budget(world, 5)
    (result,) = budget_results(world)
    assert result.status == "green" and "5 of 5 bytes" in result.evidence


def test_flattened_instructions_over_budget_are_amber(world):
    (world["home"] / "part.md").write_text("y" * 20 + "\n")
    (world["home"] / "CLAUDE.md").write_text("abcd\n@part.md\n")
    set_budget(world, 10)
    (result,) = budget_results(world)
    assert result.status == "amber"
    assert "26 bytes" in result.evidence and "budget 10" in result.evidence
    assert "instructions.max_bytes" in result.fix


def test_a_bad_budget_is_amber_naming_the_key(world):
    (world["home"] / "CLAUDE.md").write_text("abcd\n")
    set_budget(world, "lots")
    (result,) = budget_results(world)
    assert result.status == "amber" and "instructions.max_bytes" in result.evidence


def test_a_budget_on_unflattenable_instructions_is_amber(world):
    (world["home"] / "CLAUDE.md").write_text("@gone.md\n")
    set_budget(world, 100)
    (result,) = budget_results(world)
    assert result.status == "amber" and "gone.md" in result.evidence


def test_a_named_card_that_is_missing_is_amber(world):
    (world["home"] / "cards").mkdir()
    (world["home"] / "cards" / "funds.md").write_text("x\n")
    (world["home"] / "CLAUDE.md").write_text(
        "- funds: card: `cards/funds.md`\n- quotes: card: `cards/quotes.md`\n"
    )
    results = card_results(world)
    assert [r.status for r in results] == ["amber"]
    assert "cards/quotes.md" in results[0].evidence


def test_cards_all_present_are_green(world):
    (world["home"] / "cards").mkdir()
    (world["home"] / "cards" / "funds.md").write_text("x\n")
    (world["home"] / "CLAUDE.md").write_text("card: cards/funds.md\n")
    (result,) = card_results(world)
    assert result.status == "green"


def test_no_cards_named_reports_nothing(world):
    (world["home"] / "CLAUDE.md").write_text("plain rules\n")
    assert card_results(world) == []


# --[ instructions: roster table ]--------------------------------------------

BEGIN = "<!-- roster:begin -->"
END = "<!-- roster:end -->"


def give_descriptions(world, text: str = "A described agent.") -> None:
    path = world["home"] / "roster.json"
    roster = json.loads(path.read_text())
    for agent in roster["agents"].values():
        agent.setdefault("description", text)
    path.write_text(json.dumps(roster))


def roster_table_results(world) -> list:
    return [r for r in by_area(doctor.run_checks(world["ctx"], areas=["instructions"]),
                               "instructions") if "roster" in r.evidence]  # fmt: skip


def render_into_claude_md(world, body: str = "stale") -> Path:
    import roster_table

    claude_md = world["home"] / "CLAUDE.md"
    claude_md.write_text(f"intro\n{BEGIN}\n{body}\n{END}\noutro\n")
    roster_table.main([str(claude_md), "--write"])
    return claude_md


def test_current_roster_table_is_green(world):
    give_descriptions(world)
    render_into_claude_md(world)
    (result,) = roster_table_results(world)
    assert (result.status, result.evidence) == ("green", "roster table current")


def test_stale_roster_table_is_amber_with_an_unsafe_regenerate_fix(world):
    give_descriptions(world)
    claude_md = render_into_claude_md(world)
    world["home"].joinpath("roster.json").write_text(json.dumps({"agents": {
        "chief@p": {"role": "orchestrator", "home": str(world["home"]),
                    "description": "changed"}}}))  # fmt: skip
    (result,) = roster_table_results(world)
    assert result.status == "amber" and "stale" in result.evidence
    assert result.fix == f"python3 bin/roster_table.py {claude_md} --write"
    assert result.fix_safe is False


def test_missing_roster_markers_are_amber(world):
    give_descriptions(world)
    (world["home"] / "CLAUDE.md").write_text("no markers here\n")
    (result,) = roster_table_results(world)
    assert result.status == "amber" and "no roster table markers" in result.evidence


def test_agent_without_description_is_amber_and_names_it(world):
    (world["home"] / "CLAUDE.md").write_text(f"{BEGIN}\n{END}\n")
    (result,) = roster_table_results(world)
    assert result.status == "amber" and "has no description" in result.evidence


def test_no_claude_md_has_no_roster_table_to_check(world):
    (result,) = roster_table_results(world)
    assert result.status == "green" and "no CLAUDE.md" in result.evidence


# --[ specs: persona names ]---------------------------------------------------

CARD_SECTIONS = ("Lore", "Voice", "Greets", "Refuses", "Reports", "Sigil")


def write_cast_card(folder: Path, role: str, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    body = "".join(f"## {section}\nbody\n\n" for section in CARD_SECTIONS)
    (folder / f"{role}.md").write_text(f"# {name}\n\nAn epithet.\n\n{body}")


def write_spec(world, text: str, name: str = "widgets") -> Path:
    path = world["home"] / "openspec" / "specs" / name / "spec.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def reload(world) -> None:
    # The context holds the instance loaded at fixture time: reload after edits.
    world["ctx"].loaded = instance.Instance(world["home"])


def set_persona(world, agent_id: str, persona: str) -> None:
    path = world["home"] / "roster.json"
    roster = json.loads(path.read_text())
    roster["agents"][agent_id]["persona"] = persona
    path.write_text(json.dumps(roster))
    reload(world)


def use_cast(world, cast_dir: Path) -> None:
    path = world["home"] / "instance.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "cast": str(cast_dir)}))
    reload(world)


def specs_results(world) -> list:
    return doctor.run_checks(world["ctx"], areas=["specs"])


def test_persona_name_in_a_spec_is_red_naming_file_line_and_role(world):
    set_persona(world, "warden@p", "Vex")
    write_spec(world, "## Purpose\nA line.\nVex reviews the draft.\n")
    (result,) = specs_results(world)
    assert result.status == "red"
    assert "widgets/spec.md:3" in result.evidence and "'gate'" in result.evidence


def test_persona_match_is_whole_word_and_case_insensitive(world):
    set_persona(world, "warden@p", "Vex")
    write_spec(world, "VEXES are not it, but vex is.\n")
    (result,) = specs_results(world)
    assert result.status == "red" and ":1 " in result.evidence


def test_cast_card_named_like_a_role_is_not_reported(world):
    cast_dir = world["tmp"] / "cast"
    write_cast_card(cast_dir, "planner", "Planner")
    use_cast(world, cast_dir)
    set_persona(world, "planner@p", "Planner")
    write_spec(world, "The planner drafts the journey.\n")
    (result,) = specs_results(world)
    assert result.status == "green"


def test_cast_card_name_is_checked_when_it_is_not_a_role(world):
    cast_dir = world["tmp"] / "cast"
    write_cast_card(cast_dir, "orchestrator", "Hal")
    use_cast(world, cast_dir)
    write_spec(world, "Hal decides.\n")
    (result,) = specs_results(world)
    assert result.status == "red" and "'orchestrator'" in result.evidence


def test_clean_specs_are_green(world):
    set_persona(world, "warden@p", "Vex")
    write_spec(world, "## Purpose\nThe gate reviews the draft.\n")
    (result,) = specs_results(world)
    assert (result.status, result.evidence) == ("green", "1 specs; no persona names")


# --[ providers: price freshness ]---------------------------------------------

TODAY = datetime.date(2026, 11, 11)


def priced(as_of) -> dict:
    prices = {"models": {"chat": {"input": 1, "output": 2, "cache_read": 0.1}}}
    if as_of is not None:
        prices["as_of"] = as_of
    return {
        "org_providers": {"acme": ["deepseek", "subscription"]},
        "providers": {"deepseek": {"prices": prices}},
    }


def price_results(world, monkeypatch, as_of) -> list:
    monkeypatch.setattr(doctor, "today", lambda: TODAY)
    with_providers(
        world, priced(as_of), {"provider": "deepseek", "org": "acme", "phone": False}
    )
    return providers_results(world)


def test_prices_exactly_90_days_old_are_not_flagged(world, monkeypatch):
    as_of = (TODAY - datetime.timedelta(days=90)).isoformat()
    assert [r.status for r in price_results(world, monkeypatch, as_of)] == ["green"]


def test_prices_91_days_old_are_amber_with_the_fix(world, monkeypatch):
    as_of = (TODAY - datetime.timedelta(days=91)).isoformat()
    results = price_results(world, monkeypatch, as_of)
    amber = [r for r in results if r.status == "amber"]
    assert len(amber) == 1
    assert "deepseek" in amber[0].evidence
    assert (
        amber[0].fix == "update providers.deepseek.prices in the instance roster.json"
    )


def test_zero_prices_never_go_stale(world, monkeypatch):
    monkeypatch.setattr(doctor, "today", lambda: TODAY)
    roster = priced((TODAY - datetime.timedelta(days=400)).isoformat())
    roster["providers"]["deepseek"]["prices"]["models"] = {
        "chat": {"input": 0, "output": 0}
    }
    with_providers(
        world, roster, {"provider": "deepseek", "org": "acme", "phone": False}
    )
    assert [r.status for r in providers_results(world)] == ["green"]


def test_prices_without_a_valid_as_of_are_amber(world, monkeypatch):
    for as_of in (None, "last week", 20261101):
        results = price_results(world, monkeypatch, as_of)
        assert [r.status for r in results if r.status == "amber"] != []


def test_fresh_prices_add_nothing(world, monkeypatch):
    results = price_results(world, monkeypatch, TODAY.isoformat())
    assert [r.status for r in results] == ["green"]


def test_provider_without_prices_adds_nothing(world):
    with_providers(
        world,
        {
            "org_providers": {"acme": ["deepseek", "subscription"]},
            "providers": {"deepseek": {}},
        },
        {"provider": "deepseek", "org": "acme"},
    )
    assert [r.status for r in providers_results(world)] == ["green"]


# --[ providers: the model matrix ]---------------------------------------------

OFFERED = {"models": {"ds-pro": {}, "ds-flash": {}}}
ALL_TIERS = {"smart": ["ds-pro"], "standard": ["ds-flash"], "fast": ["ds-flash"]}


def matrix_results(world, models: dict) -> list:
    with_providers(
        world,
        {
            "org_providers": {"acme": ["deepseek", "subscription"]},
            "providers": {"deepseek": {"opencode": OFFERED, "models": models}},
        },
        {"provider": "deepseek", "org": "acme"},
    )
    return [r for r in providers_results(world) if "deepseek:" in r.evidence]


def test_a_provider_serving_every_tier_is_green_with_its_matrix(world):
    (matrix,) = matrix_results(world, ALL_TIERS)
    assert matrix.status == doctor.GREEN
    assert "smart ds-pro" in matrix.evidence
    assert "fast ds-flash" in matrix.evidence


def test_a_tier_with_no_model_is_reported_not_flagged(world):
    (matrix,) = matrix_results(world, {"smart": ["ds-pro"], "standard": ["ds-flash"]})
    assert matrix.status == doctor.GREEN
    assert "no fast" in matrix.evidence


def test_a_model_the_provider_does_not_offer_is_red_naming_both(world):
    (matrix,) = matrix_results(world, ALL_TIERS | {"fast": ["ds-ghost"]})
    assert matrix.status == doctor.RED
    assert "deepseek" in matrix.evidence and "ds-ghost" in matrix.evidence


def test_a_provider_naming_no_tiers_adds_no_matrix_line(world):
    with_providers(
        world,
        {
            "org_providers": {"acme": ["deepseek", "subscription"]},
            "providers": {"deepseek": {"opencode": OFFERED}},
        },
        {"provider": "deepseek", "org": "acme"},
    )
    assert [r.status for r in providers_results(world)] == ["green"]


# --[ providers: the budget line ]----------------------------------------------

BUDGET = {"budget": {"monthly_credits": 4000, "work_threshold": 2000,
                     "personal_threshold": 1000}}  # fmt: skip


def budget_world(world, answer: tuple) -> None:
    with_providers(
        world,
        {
            "org_providers": {"acme": ["deepseek", "subscription"]},
            "providers": {"deepseek": BUDGET},
        },
        {"provider": "deepseek", "org": "acme"},
    )
    world["fake"].answers[("true",)] = answer


def test_a_budget_command_line_is_printed(world):
    line = "deepseek 2026-11: work 12.0/2000, personal 3.0/1000"
    budget_world(world, (0, line))
    results = providers_results(world)
    printed = [r for r in results if line in r.evidence]
    assert [r.status for r in printed] == [doctor.GREEN]


def test_a_failing_budget_command_is_amber(world):
    budget_world(world, (1, ""))
    amber = [r for r in providers_results(world) if r.status == doctor.AMBER]
    assert len(amber) == 1
    assert "exited 1" in amber[0].evidence and amber[0].fix


def test_a_budget_command_with_no_output_is_amber(world):
    budget_world(world, (0, ""))
    amber = [r for r in providers_results(world) if r.status == doctor.AMBER]
    assert len(amber) == 1 and "printed nothing" in amber[0].evidence


def test_a_budget_without_the_command_binding_is_amber(world):
    with_providers(
        world,
        {
            "org_providers": {"acme": ["deepseek", "subscription"]},
            "providers": {"deepseek": BUDGET},
        },
        {"provider": "deepseek", "org": "acme"},
    )
    inst_path = world["home"] / "instance.json"
    inst = json.loads(inst_path.read_text())
    del inst["services"]["swarm"]
    inst_path.write_text(json.dumps(inst))
    world["ctx"] = doctor.make_context(
        pointer=world["ctx"].pointer, claude_json=world["ctx"].claude_json,
        unit_dir=world["ctx"].unit_dir, run=world["fake"].run,
        live_sessions=world["fake"].live, engine_home=world["home"],
        state_dir=world["ctx"].state_dir,
    )  # fmt: skip
    amber = [r for r in providers_results(world) if r.status == doctor.AMBER]
    assert len(amber) == 1 and "budget_command" in amber[0].evidence


# --[ opencode ]--------------------------------------------------------------

OPENCODE_ACTIVE = ("systemctl", "--user", "is-active", doctor.oc_service.UNIT_NAME)
TAILSCALE_IP = ("tailscale", "ip", "-4")
RC_UNITS = ("systemctl", "--user", "list-unit-files", "claude-rc-*")


def opencode_results(world) -> list:
    return by_area(doctor.run_checks(world["ctx"], areas=["opencode"]), "opencode")


def with_server_unit(world, host="192.0.2.9", binary=None) -> None:
    units = world["ctx"].unit_dir
    units.mkdir(parents=True, exist_ok=True)
    (units / doctor.oc_service.UNIT_NAME).write_text(oc_service_unit(host, binary))


def oc_service_unit(host: str, binary: str | None = None) -> str:
    pin = f" --opencode-bin {binary}" if binary else ""
    return (
        "[Service]\n"
        f"ExecStart=/usr/bin/python3 /engine/bin/oc_service.py --hostname {host} --port 4096{pin}\n"
    )


def write_session_state(world, ok=True, session="ses_a", title="chief@p: t") -> None:
    path = world["ctx"].state_dir / doctor.oc_service.STATE_FILE.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"ok": ok, "session": session, "title": title}))


def test_no_server_unit_is_red_naming_the_installer(world):
    (world["ctx"].unit_dir / doctor.oc_service.UNIT_NAME).unlink()
    result = opencode_results(world)[0]
    assert result.status == "red"
    assert "oc_service.py install" in result.fix


def test_inactive_server_is_red_with_a_safe_restart(world):
    world["fake"].answers[OPENCODE_ACTIVE] = (3, "inactive")
    red = [r for r in opencode_results(world) if r.status == "red"]
    assert any("restart" in (r.fix or "") for r in red)
    assert any(r.fix_safe for r in red)


def test_active_server_with_a_recorded_session_is_green(world):
    world["fake"].answers[OPENCODE_ACTIVE] = (0, "active")
    world["fake"].answers[TAILSCALE_IP] = (0, "192.0.2.9")
    write_session_state(world)
    assert worst(opencode_results(world)) == "green"


def test_no_open_session_is_green_never_created(world):
    # D4: the start-time session is gone, so its absence is not a fault.
    write_session_state(world, session=None)
    world["fake"].answers[OPENCODE_ACTIVE] = (0, "active")
    world["fake"].answers[TAILSCALE_IP] = (0, "192.0.2.9")
    results = opencode_results(world)
    assert worst(results) == "green"
    assert any("no session open" in r.evidence for r in results)


def test_a_failed_health_record_is_amber_naming_the_journal(world):
    (world["ctx"].state_dir / doctor.oc_service.STATE_FILE.name).unlink()
    world["fake"].answers[OPENCODE_ACTIVE] = (0, "active")
    world["fake"].answers[TAILSCALE_IP] = (0, "192.0.2.9")
    amber = [r for r in opencode_results(world) if r.status == "amber"]
    assert amber and "retinue-health" in amber[0].fix


def test_address_drift_is_red_naming_install(world):
    with_server_unit(world, host="192.0.2.1")
    world["fake"].answers[OPENCODE_ACTIVE] = (0, "active")
    world["fake"].answers[TAILSCALE_IP] = (0, "192.0.2.9")
    write_session_state(world)
    red = [r for r in opencode_results(world) if r.status == "red"]
    assert any("192.0.2.1" in r.evidence and "install" in (r.fix or "") for r in red)


def test_a_failed_spend_tick_is_amber(world):
    path = world["ctx"].state_dir / doctor.session_spend.STATE_FILE.name
    path.write_text(
        json.dumps({"month": "2026-11", "sessions": {}, "error": "URLError"})
    )
    amber = [r for r in opencode_results(world) if r.status == "amber"]
    assert amber and "URLError" in amber[0].evidence


# --[ opencode: the binary the shell entry points run ]-----------------------


def binary_lines(world) -> list:
    return [
        r
        for r in opencode_results(world)
        if r.evidence.startswith(("binary ", "no opencode binary", "shell runs"))
        or "opencode.bin" in r.evidence
    ]


def set_opencode_bin(world, value) -> None:
    # load-time shape checks are behind us: the doctor judges the value.
    data = {k: v for k, v in world["ctx"].loaded.data.items() if k != "opencode"}
    if value is not None:
        data["opencode"] = {"bin": value}
    world["ctx"].loaded.data = data


def test_the_resolved_binary_is_reported_green(world):
    (line,) = binary_lines(world)
    assert line.status == "green" and str(world["shell_bin"]) in line.evidence


def test_a_configured_binary_that_is_missing_is_red_with_the_fix(world):
    gone = world["tmp"] / "gone" / "opencode"
    set_opencode_bin(world, str(gone))
    (line,) = binary_lines(world)
    assert line.status == "red" and str(gone) in line.evidence
    assert "opencode.bin" in line.fix


def test_nothing_resolving_is_red_naming_the_units_binary(world, monkeypatch):
    unit_bin = "/opt/opencode/2.2.7/opencode"
    with_server_unit(world, binary=unit_bin)
    monkeypatch.setattr(instance.shutil, "which", lambda name: None)
    set_opencode_bin(world, None)
    (line,) = binary_lines(world)
    assert line.status == "red"
    assert unit_bin in line.fix


def test_shell_and_unit_disagreeing_is_amber_naming_both(world, tmp_path):
    unit_bin = tmp_path / "unit-opencode"
    unit_bin.write_text("#!/bin/sh\n")
    unit_bin.chmod(0o755)
    with_server_unit(world, binary=str(unit_bin))
    (line,) = binary_lines(world)
    assert line.status == "amber"
    assert str(world["shell_bin"]) in line.evidence and str(unit_bin) in line.evidence


def test_a_symlink_to_the_units_binary_is_not_a_mismatch(world, tmp_path):
    unit_bin = tmp_path / "versions/2.2.7/opencode"
    unit_bin.parent.mkdir(parents=True)
    unit_bin.write_text("#!/bin/sh\n")
    unit_bin.chmod(0o755)
    link = tmp_path / "bin" / "opencode-link"
    link.symlink_to(unit_bin)
    with_server_unit(world, binary=str(unit_bin))
    set_opencode_bin(world, str(link))
    (line,) = binary_lines(world)
    assert line.status == "green"


# --[ knowledge ]-------------------------------------------------------------


def knowledge_results(world):
    return by_area(doctor.run_checks(world["ctx"], areas=["knowledge"]), "knowledge")


def test_no_project_is_green(world):
    world["ctx"].loaded.data["orgs"] = {}
    results = knowledge_results(world)
    assert [r.status for r in results] == ["green"]


def test_a_missing_root_is_amber_with_the_fix(world):
    world["ctx"].loaded.data["orgs"] = {
        "acme": {"knowledge": [str(world["tmp"] / "gone")]}
    }
    results = knowledge_results(world)
    assert any(r.status == "amber" and "gone" in r.evidence for r in results)
    assert any("orgs.acme.knowledge" in (r.fix or "") for r in results)


def test_a_readable_root_is_green(world):
    root = world["tmp"] / "docs"
    root.mkdir()
    world["ctx"].loaded.data["orgs"] = {"acme": {"knowledge": [str(root)]}}
    results = knowledge_results(world)
    assert [r.status for r in results] == ["green"]
    assert "1 projects" in results[0].evidence


def test_a_proposal_folder_that_cannot_be_written_is_red(world, monkeypatch):
    world["ctx"].loaded.data["orgs"] = {}
    monkeypatch.setattr(
        world["ctx"].loaded, "knowledge_proposals", lambda: world["tmp"] / "proposals"
    )
    (world["tmp"] / "proposals").mkdir()
    monkeypatch.setattr(doctor.os, "access", lambda path, mode: False)
    results = knowledge_results(world)
    assert any(r.status == "red" and "not writable" in r.evidence for r in results)


# --[ logs ]-------------------------------------------------------------------


def _write_rows(world, folder: str, rows: list) -> None:
    # Rows land in this month's file of the folder, timed now (UTC: the world's zone).
    when = datetime.datetime.now(datetime.timezone.utc)
    base = world["home"] / "shared-context" / folder
    base.mkdir(parents=True, exist_ok=True)
    with (base / f"{when:%Y-%m}.jsonl").open("a") as f:
        for row in rows:
            f.write(json.dumps({"ts": when.isoformat(), **row}) + "\n")


def test_logs_green_when_every_row_names_a_roster_agent(world):
    _write_rows(world, "opencode-ledger", [
        {"agent": "planner@p", "org": "p", "cost_usd": 1.0, "unattributed": False}])  # fmt: skip
    results = doctor.check_logs(world["ctx"])
    assert [r.status for r in results] == [doctor.GREEN]


def test_logs_red_for_a_non_roster_agent_under_an_org_without_persona_titles(world):
    _write_rows(world, "delegations", [{"agent": "Plan@p", "org": "p", "error": None}])
    results = doctor.check_logs(world["ctx"])
    assert [r.status for r in results] == [doctor.RED]
    assert "1 row(s)" in results[0].evidence
    assert "Plan" not in repr(results)


def test_logs_amber_for_a_non_roster_agent_under_an_opted_org(world, monkeypatch):
    monkeypatch.setattr(world["ctx"].loaded, "persona_titles", lambda org: True)
    _write_rows(world, "delegations", [{"agent": "Plan@p", "org": "p", "error": None}])
    results = doctor.check_logs(world["ctx"])
    assert [r.status for r in results] == [doctor.AMBER]
    assert "Plan" not in repr(results)


def test_logs_amber_for_unattributed_spend_counts_and_sums_only(world):
    _write_rows(world, "opencode-ledger", [
        {"agent": None, "org": "p", "unattributed": True, "cost_usd": 1.11,
         "session_id": "ses_secret9", "task": "secret-task", "title": "Plan@p: secret"},
        {"agent": None, "org": "p", "unattributed": True, "cost_usd": 2.22,
         "session_id": "ses_secret8"},
    ])  # fmt: skip
    results = doctor.check_logs(world["ctx"])
    assert [r.status for r in results] == [doctor.AMBER]
    text = repr(results)
    assert "2 row(s) $3.33" in text
    for leaked in (
        "ses_secret9",
        "ses_secret8",
        "secret-task",
        "Plan@p",
        "1.11",
        "2.22",
    ):
        assert leaked not in text


def test_logs_amber_for_a_registry_line_with_no_agent(world):
    spawned = world["home"] / "shared-context" / "spawned.json"
    spawned.write_text(json.dumps({"ses_x": {"name": "x", "cwd": str(world["home"])}}))
    results = doctor.check_logs(world["ctx"])
    assert [r.status for r in results] == [doctor.AMBER]
    assert "registry line" in results[0].evidence


def test_logs_count_a_row_with_no_agent_as_unattributed_spend(world):
    _write_rows(world, "opencode-ledger", [
        {"agent": "", "org": "p", "cost_usd": 0.5, "priced": True, "session_id": "ses_q"}])  # fmt: skip
    results = doctor.check_logs(world["ctx"])
    assert [r.status for r in results] == [doctor.AMBER]
    assert "unattributed spend: p 1 row(s) $0.50" in results[0].evidence
    assert "ses_q" not in repr(results)


def test_pulse_over_its_cpu_budget_is_amber_and_names_the_fraction(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (
        0,
        '{"version": 1, "ok": true, "at": 1, "cpu": 0.05}',
    )
    result = pets_results(world)[0]
    assert result.status == "amber"
    assert "0.050" in result.evidence
    assert result.fix_safe is True


def test_pulse_under_its_cpu_budget_is_green(world):
    with_pulse_unit(world)
    write_annotations(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (
        0,
        '{"version": 1, "ok": true, "at": 1, "cpu": 0.012}',
    )
    assert worst(pets_results(world)) == "green"


def test_a_pulse_without_a_cpu_figure_is_not_judged_on_cpu(world):
    with_pulse_unit(world)
    write_annotations(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (0, '{"version": 1, "ok": true, "at": 1}')
    assert worst(pets_results(world)) == "green"


def test_a_pulse_up_with_no_annotations_is_amber_and_names_the_annotator(world):
    with_pulse_unit(world)
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (0, '{"version": 1, "ok": true, "at": 1}')
    results = pets_results(world)
    assert results[0].status == "green"  # the pulse itself is fine
    assert results[1].status == "amber"
    assert "no annotations" in results[1].evidence


def test_stale_annotations_are_amber(world):
    with_pulse_unit(world)
    write_annotations(world, age=3600)  # past its 1800 s ttl
    world["fake"].answers[PULSE_ACTIVE] = (0, "active")
    world["fake"].answers[PULSE_HEALTH] = (0, '{"version": 1, "ok": true, "at": 1}')
    results = pets_results(world)
    assert results[1].status == "amber"
    assert "stale" in results[1].evidence


def test_an_opencode_agent_naming_an_unreachable_tool_is_red(world):
    with_providers(
        world,
        {"org_providers": {"acme": ["deepseek", "subscription"]}},
        {
            "provider": "deepseek",
            "org": "acme",
            "harness": "opencode",
            "model": "deepseek/deepseek-chat",
            "allowed_tools": ["Read", "Task"],
        },
    )
    results = providers_results(world)
    assert [r.status for r in results] == ["red"]
    assert "Task" in results[0].evidence
    assert "opencode" in results[0].evidence
    assert results[0].fix


# A delegated OpenCode run strips XDG_RUNTIME_DIR; systemctl --user then
# reports every unit as down. doctor fills it in from /run/user/<uid>.
def test_command_env_fills_missing_runtime_dir(tmp_path):
    (tmp_path / "1000").mkdir()
    env = doctor.command_env({"HOME": "/h"}, 1000, tmp_path)
    assert env == {"HOME": "/h", "XDG_RUNTIME_DIR": str(tmp_path / "1000")}


def test_command_env_keeps_a_set_runtime_dir(tmp_path):
    (tmp_path / "1000").mkdir()
    env = doctor.command_env({"XDG_RUNTIME_DIR": "/elsewhere"}, 1000, tmp_path)
    assert env["XDG_RUNTIME_DIR"] == "/elsewhere"


def test_command_env_leaves_it_out_when_the_folder_is_missing(tmp_path):
    assert "XDG_RUNTIME_DIR" not in doctor.command_env({}, 1000, tmp_path)


# --[ providers: a local model's health row ]----------------------------------

LOCAL_BLOCK = {
    "npm": "@ai-sdk/openai-compatible",
    "options": {"baseURL": "http://127.0.0.1:1/v1"},
    "models": {"gpt-oss-20b": {}},
}


def local_results(world, monkeypatch, why=None, unit_state="active", ttft=1.2):
    import provider_health

    with_providers(
        world,
        {
            "org_providers": {"acme": ["local", "subscription"]},
            "providers": {
                "local": {
                    "opencode": LOCAL_BLOCK,
                    "models": {"fast": ["gpt-oss-20b"]},
                    "health": {
                        "url": "http://127.0.0.1:1/health",
                        "ready": {"maintenance": "serving"},
                        "unit": "model.service",
                    },
                }
            },
        },
        {"provider": "subscription", "org": "acme"},
    )
    world["fake"].answers[("systemctl", "--user", "is-active", "model.service")] = (
        0 if unit_state == "active" else 3,
        unit_state + "\n",
    )
    monkeypatch.setattr(provider_health, "probe", lambda record, timeout=3.0: why)
    monkeypatch.setattr(provider_health, "first_token_s", lambda base, model: ttft)
    return [r for r in providers_results(world) if r.evidence.startswith("local: unit")]


def test_a_serving_local_model_is_green_with_unit_health_and_first_token(
    world, monkeypatch
):
    (row,) = local_results(world, monkeypatch)
    assert row.status == doctor.GREEN
    assert "model.service active" in row.evidence
    assert "health ready" in row.evidence and "first token 1.2 s" in row.evidence


def test_a_stopped_local_model_is_amber_with_a_restart_fix(world, monkeypatch):
    (row,) = local_results(
        world, monkeypatch, why="did not answer", unit_state="inactive"
    )
    assert row.status == doctor.AMBER
    assert "skipped by the walk" in row.evidence
    assert row.fix == "systemctl --user restart model.service"
    assert "first token" not in row.evidence


# --[ front-end area (t3code-front-end) ]------------------------------------


@pytest.fixture
def with_front_end(world, tmp_path, monkeypatch):
    import front_end
    from doctor_checks import front_end as fe_check

    world["ctx"].loaded.data["front_end"] = "t3code"
    services = world["ctx"].home / "services/t3code"
    services.mkdir(parents=True)
    (services / "version").write_text("0.1.13\n")
    (services / "policy.json").write_text('{"telemetry": false}\n')
    system = tmp_path / "etc-policy.json"
    system.write_text('{"telemetry": false}\n')
    monkeypatch.setattr(fe_check, "SYSTEM_POLICY", system)
    monkeypatch.setattr(fe_check.shutil, "which", lambda name: "/usr/local/bin/" + name)
    monkeypatch.setattr(front_end, "FALLBACKS_FILE", tmp_path / "fallbacks.jsonl")
    ports = []
    monkeypatch.setattr(fe_check, "service_up", lambda port: ports.append(port) or True)
    return {
        "ports": ports,
        "services": services,
        "system": system,
        "fallbacks": tmp_path / "fallbacks.jsonl",
    }


def front(world):
    return by_area(doctor.run_checks(world["ctx"], areas=["front-end"]), "front-end")


def test_no_front_end_is_one_green_line(world):
    results = front(world)
    assert [r.status for r in results] == ["green"]
    assert "no front-end" in results[0].evidence


def test_healthy_front_end_is_green(world, with_front_end):
    assert {r.status for r in front(world)} == {"green"}


def test_a_stopped_service_is_amber_with_the_install_fix(
    world, with_front_end, monkeypatch
):
    from doctor_checks import front_end as fe_check

    monkeypatch.setattr(fe_check, "service_up", lambda port: False)
    (amber,) = [r for r in front(world) if r.status == "amber"]
    assert "127.0.0.1:3773" in amber.evidence and "t3 service install" in amber.fix


def test_the_service_port_can_be_recorded(world, with_front_end):
    (with_front_end["services"] / "port").write_text("4000\n")
    front(world)
    assert with_front_end["ports"] == [4000]


def test_service_up_connects_to_loopback():
    import socket

    from doctor_checks import front_end as fe_check

    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert fe_check.service_up(port)
    assert not fe_check.service_up(port)


def test_policy_drift_is_red(world, with_front_end):
    with_front_end["system"].write_text('{"telemetry": true}\n')
    red = [r for r in front(world) if r.status == "red"]
    assert (
        len(red) == 1 and "differs" in red[0].evidence and "sudo install" in red[0].fix
    )


def test_missing_pin_and_cli_are_red(world, with_front_end, monkeypatch):
    from doctor_checks import front_end as fe_check

    (with_front_end["services"] / "version").unlink()
    monkeypatch.setattr(fe_check.shutil, "which", lambda name: None)
    red = [r.evidence for r in front(world) if r.status == "red"]
    assert any("not installed" in e for e in red) and any("version" in e for e in red)


def test_fallbacks_this_week_are_amber(world, with_front_end):
    import time as _time

    with_front_end["fallbacks"].write_text(
        json.dumps(
            {"at": _time.time() - 60, "name": "x", "reason": "t3 does not answer"}
        )
        + "\n"
        + json.dumps({"at": 0, "name": "old", "reason": "ancient"})
        + "\n"
    )
    amber = [r for r in front(world) if r.status == "amber"]
    assert len(amber) == 1
    assert (
        amber[0].evidence.startswith("1 open(s)")
        and "does not answer" in amber[0].evidence
    )


def release_rows(world) -> list:
    from doctor_checks.instance import check_release

    rows = check_release(world["ctx"])
    # It runs inside the instance area.
    assert all(r in by_area(doctor.run_checks(world["ctx"]), "instance") for r in rows)
    return rows


def test_no_release_json_says_nothing(world):
    assert release_rows(world) == []


def test_release_json_states_are_green_red_and_amber(world):
    # engine-release-install 2.4: current at the adopted version is green,
    # current elsewhere red, a dev checkout amber.
    opt = world["tmp"] / "opt"
    (opt / "gate/0.2.0").mkdir(parents=True)
    (opt / "gate/current").symlink_to("0.2.0")
    (opt / "pets/0.1.0").mkdir(parents=True)
    (opt / "pets/current").symlink_to("0.0.9")
    entry = {"commit": "c" * 40}
    (world["home"] / "release.json").write_text(json.dumps({"opt": str(opt), "products": {
        "gate": {**entry, "version": "0.2.0"},
        "pets": {**entry, "version": "0.1.0"},
        "cast": {**entry, "version": "0.1.0", "dev": "/src/casts"},
    }}))  # fmt: skip
    rows = {r.evidence.split()[0]: r for r in release_rows(world)}
    assert rows["gate"].status == "green"
    assert rows["pets"].status == "red" and "points at 0.0.9" in rows["pets"].evidence
    assert "adopt.py pets 0.1.0" in rows["pets"].fix
    assert rows["cast"].status == "amber" and "--no-dev" in rows["cast"].fix


def adopt_from(world, name: str, dev: str | None = None) -> Path:
    # release.json adopting `name` from a source checkout in tmp; returns it.
    source = world["tmp"] / "src" / name
    source.mkdir(parents=True)
    opt = world["tmp"] / "opt"
    (opt / name / "0.1.0").mkdir(parents=True)
    (opt / name / "current").symlink_to("0.1.0")
    (world["home"] / "release.json").write_text(json.dumps({"opt": str(opt), "products": {
        name: {"version": "0.1.0", "commit": "c" * 40, "source": str(source), "dev": dev},
    }}))  # fmt: skip
    return source


def checkout_rows(world) -> list:
    return [r for r in release_rows(world) if "runs from its checkout" in r.evidence]


def test_an_adopted_product_named_by_nothing_is_quiet(world):
    adopt_from(world, "engine")
    assert checkout_rows(world) == []


def test_paths_into_an_adopted_checkout_are_red(world):
    # engine-release-install 5.1: units, skill links and @ imports.
    source = adopt_from(world, "engine")
    (source / "skills/learn").mkdir(parents=True)
    units = world["ctx"].unit_dir
    units.mkdir(exist_ok=True)
    (units / "retinue-spend.service").write_text(
        f"ExecStart=python3 {source}/bin/x.py\n"
    )
    (units / "other.service").write_text(f"ExecStart=python3 {source}/bin/x.py\n")
    skills = world["agent_repo"] / ".claude/skills"
    skills.mkdir(parents=True)
    (skills / "learn").symlink_to(source / "skills/learn")
    (world["agent_repo"] / "CLAUDE.md").write_text(f"# x\n@{source}/roles/planner.md\n")
    (row,) = checkout_rows(world)
    assert row.status == "red"
    assert "unit retinue-spend.service" in row.evidence
    assert "other.service" not in row.evidence  # not the product's unit
    assert "skill link" in row.evidence and "@ import" in row.evidence
    assert "--dev" in row.fix


def test_a_dev_checkout_is_not_red_twice(world):
    source = adopt_from(world, "engine", dev="/somewhere")
    units = world["ctx"].unit_dir
    units.mkdir(exist_ok=True)
    (units / "retinue-spend.service").write_text(
        f"ExecStart=python3 {source}/bin/x.py\n"
    )
    assert checkout_rows(world) == []
    assert [r.status for r in release_rows(world)] == ["amber"]


def test_a_doctor_running_from_the_adopted_engines_checkout_is_red(world):
    source = adopt_from(world, "engine")
    world["ctx"].engine_home = source
    (row,) = checkout_rows(world)
    assert "this doctor's own engine" in row.evidence


def test_a_malformed_release_json_is_red(world):
    (world["home"] / "release.json").write_text("{")
    (row,) = release_rows(world)
    assert row.status == "red" and "not JSON" in row.evidence


def test_a_gate_off_its_pin_is_amber_with_the_fix(world, monkeypatch):
    import gate_pin

    monkeypatch.setattr(
        gate_pin,
        "compare",
        lambda engine: [(False, "gate checkout at abc1234, the engine pins 0.1.0")],
    )
    pins = [
        r
        for r in by_area(doctor.run_checks(world["ctx"]), "gate")
        if "pin" in r.evidence
    ]
    assert [r.status for r in pins] == ["amber"]
    assert "gate_pin.py set" in pins[0].fix


def test_the_engines_bundled_gate_running_is_red(world, monkeypatch, tmp_path):
    # engine-release-install F1: no gate found, the engine's old copy runs.
    monkeypatch.setenv("RETINUE_GATE_DIR", str(tmp_path / "no-gate"))
    rows = [
        r
        for r in by_area(doctor.run_checks(world["ctx"]), "gate")
        if "older gate/" in r.evidence
    ]
    assert [r.status for r in rows] == ["red"]
    assert "RETINUE_GATE_DIR" in rows[0].fix


def test_a_gate_checkout_with_uncommitted_changes_is_amber_with_its_fix(
    world, monkeypatch
):
    import gate_pin

    monkeypatch.setattr(
        gate_pin,
        "compare",
        lambda engine: [
            (True, "gate checkout at the pin"),
            (
                False,
                "the gate checkout has 1 uncommitted change(s): the live guards run",
                "commit or discard them in /x/retinue-gate; build in a worktree",
            ),
        ],
    )
    rows = [
        r
        for r in by_area(doctor.run_checks(world["ctx"]), "gate")
        if "gate checkout" in r.evidence
    ]
    assert [r.status for r in rows] == ["green", "amber"]
    assert rows[1].fix.startswith("commit or discard them in /x/retinue-gate")


def test_hooks_on_the_engines_old_gate_copy_are_amber(world):
    # gate-standalone 6.2: they still fire, but the pin no longer vouches.
    # The world's engine is the instance; the live gate is the suite's own.
    old = world["home"] / "gate"
    old.mkdir()
    for name in GATE_FILES:
        (old / name).write_text("")
    (world["agent_repo"] / ".claude/settings.json").write_text(
        json.dumps(settings_for(old))
    )
    world["ctx"].loaded.roster["agents"]["planner@p"]["harness"] = "claude"
    planner = [
        r
        for r in by_area(doctor.run_checks(world["ctx"]), "gate")
        if r.agent == "planner@p"
    ]
    assert [r.status for r in planner] == ["amber"]
    assert "migrate_gate_hooks.py apply" in planner[0].fix


# --[ web search ]--------------------------------------------------------------


def _search_ctx(provider, tools, harness="opencode"):
    from types import SimpleNamespace

    loaded = SimpleNamespace(
        opencode_websearch=lambda: provider,
        roster={"agents": {"a@x": {"harness": harness, "allowed_tools": tools}}},
    )
    return SimpleNamespace(loaded=loaded)


def test_websearch_listed_but_off_is_amber_and_names_the_agent():
    from doctor_checks import opencode as oc_checks

    lines = oc_checks._websearch_lines(_search_ctx(None, ["Read", "WebSearch"]))
    assert [r.status for r in lines] == ["amber"]
    assert "a@x" in lines[0].evidence and "opencode.websearch" in lines[0].fix


@pytest.mark.parametrize(
    "provider, tools, harness",
    [("exa", ["WebSearch"], "opencode"), (None, ["Read"], "opencode"),
     (None, ["WebSearch"], "claude")],
)  # fmt: skip
def test_websearch_is_quiet_when_on_unlisted_or_not_opencode(provider, tools, harness):
    from doctor_checks import opencode as oc_checks

    assert oc_checks._websearch_lines(_search_ctx(provider, tools, harness)) == []
