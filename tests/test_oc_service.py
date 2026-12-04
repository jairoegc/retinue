# ----------------------------------------------------------------------------
#  FILE     test_oc_service.py
#  PURPOSE  Prove the server unit, its env file, the ensure and the health
#           tick, without touching systemd or the network.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     Every test injects a fake runner or a fake client: nothing here
#           starts a process or opens a socket.
# ----------------------------------------------------------------------------
"""Tests for bin/oc_service.py."""

import json
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import oc_service

SENTINEL = "unit-test-password"


def make_env_file(tmp_path: Path) -> Path:
    path = tmp_path / "server.env"
    oc_service.write_env_file(path, SENTINEL)
    return path


# --[ 1. env file ]------------------------------------------------------------


def test_env_file_is_created_with_owner_only_mode(tmp_path):
    path = make_env_file(tmp_path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert oc_service.read_password(path) == SENTINEL


def test_env_file_is_never_overwritten(tmp_path):
    path = make_env_file(tmp_path)
    assert oc_service.write_env_file(path, "another") is False
    assert oc_service.read_password(path) == SENTINEL


def test_env_file_refuses_an_empty_password(tmp_path):
    with pytest.raises(ValueError):
        oc_service.write_env_file(tmp_path / "server.env", "")


def test_read_password_without_the_line_names_the_file(tmp_path):
    path = tmp_path / "server.env"
    path.write_text("SOMETHING=else\n")
    with pytest.raises(ValueError) as caught:
        oc_service.read_password(path)
    assert str(path) in str(caught.value)


# --[ 2. unit text ]-----------------------------------------------------------


def unit_kwargs(tmp_path):
    return {
        "python": "/usr/bin/python3",
        "serve": "/engine/bin/oc_serve.py",
        "service": "/engine/bin/oc_service.py",
        "hostname": "192.0.2.9",
        "port": 4096,
        "opencode_bin": "/opt/opencode/bin/opencode",
        "env_file": tmp_path / "server.env",
        "config_file": tmp_path / "config/opencode.json",
        "home": tmp_path / "orchestrator",
        "path": "/usr/bin:/bin",
    }


def test_unit_binds_the_tailscale_address_and_reads_the_env_file(tmp_path):
    text = oc_service.render_unit(**unit_kwargs(tmp_path))
    assert "--hostname 192.0.2.9" in text
    assert f"EnvironmentFile={tmp_path / 'server.env'}" in text
    assert "Restart=always" in text
    assert "WantedBy=default.target" in text


def test_unit_runs_the_server_and_ensures_with_the_manager(tmp_path):
    text = oc_service.render_unit(**unit_kwargs(tmp_path))
    exec_lines = [l for l in text.splitlines() if l.startswith("ExecStart=")]
    post_lines = [l for l in text.splitlines() if l.startswith("ExecStartPost=")]
    assert exec_lines[0].startswith(
        "ExecStart=/usr/bin/python3 /engine/bin/oc_serve.py "
    )
    assert "ensure" not in exec_lines[0]
    assert "/engine/bin/oc_service.py ensure" in post_lines[0]


def test_unit_waits_for_the_tailnet_address_before_binding(tmp_path):
    text = oc_service.render_unit(**unit_kwargs(tmp_path))
    pre = [l for l in text.splitlines() if l.startswith("ExecStartPre=")]
    assert len(pre) == 1
    assert "tailscale ip -4" in pre[0]


def test_unit_ensure_never_fails_the_start(tmp_path):
    text = oc_service.render_unit(**unit_kwargs(tmp_path))
    ensure_lines = [l for l in text.splitlines() if l.startswith("ExecStartPost=")]
    assert len(ensure_lines) == 1
    assert ensure_lines[0].startswith("ExecStartPost=-")
    assert "ensure" in ensure_lines[0]


def test_sessions_inherit_the_users_local_bin_first(tmp_path):
    path = oc_service.unit_path("/usr/bin/python3", tmp_path)
    assert path.split(":")[0] == str(tmp_path / ".local/bin")
    assert "/usr/bin" in path.split(":")


def test_unit_carries_no_password(tmp_path):
    text = oc_service.render_unit(**unit_kwargs(tmp_path))
    assert SENTINEL not in text


def test_parse_unit_address_reads_what_the_unit_serves(tmp_path):
    text = oc_service.render_unit(**unit_kwargs(tmp_path))
    assert oc_service.parse_unit_address(text) == ("192.0.2.9", 4096)


def test_parse_unit_address_falls_back_without_an_exec_start():
    assert oc_service.parse_unit_address("") == ("127.0.0.1", oc_service.DEFAULT_PORT)


def test_health_timer_runs_every_configured_tick():
    _, timer = oc_service.render_health_units(
        python="/usr/bin/python3",
        service="/engine/bin/oc_service.py",
        env_file=Path("/tmp/server.env"),
        config_file=Path("/tmp/opencode.json"),
    )
    assert f"OnUnitActiveSec={oc_service.HEALTH_TICK_SECONDS}" in timer
    assert "WantedBy=timers.target" in timer


def test_write_if_changed_is_idempotent(tmp_path):
    path = tmp_path / "unit.service"
    assert oc_service.write_if_changed(path, "one\n") is True
    assert oc_service.write_if_changed(path, "one\n") is False
    assert oc_service.write_if_changed(path, "two\n") is True


# --[ 3. tailscale ]-----------------------------------------------------------


def test_tailscale_ipv4_returns_the_first_address():
    done = SimpleNamespace(returncode=0, stdout="192.0.2.9\n", stderr="")
    assert oc_service.tailscale_ipv4(lambda *a, **k: done) == "192.0.2.9"


def test_tailscale_ipv4_refuses_when_the_tailnet_is_down():
    done = SimpleNamespace(returncode=1, stdout="", stderr="no address")
    with pytest.raises(RuntimeError) as caught:
        oc_service.tailscale_ipv4(lambda *a, **k: done)
    assert "tailnet" in str(caught.value)


def test_tailscale_ipv4_names_a_missing_binary():
    def missing(*a, **k):
        raise FileNotFoundError("tailscale")

    with pytest.raises(RuntimeError) as caught:
        oc_service.tailscale_ipv4(missing)
    assert "not installed" in str(caught.value)


# --[ 4. ensure ]--------------------------------------------------------------


class FakeClient:
    def __init__(self, sessions=None, ready_after=0):
        self.sessions = sessions or []
        self.ready_after = ready_after
        self.calls = []
        self.created = []
        self.moved = []

    def list_sessions(self):
        self.calls.append("list")
        if self.ready_after > 0:
            self.ready_after -= 1
            raise RuntimeError("not up")
        return self.sessions

    def create_session(self, title):
        self.calls.append("create")
        self.created.append(title)
        return "ses_new"

    def move_session(self, session_id, directory):
        self.calls.append("move")
        self.moved.append((session_id, directory))


LABEL = "chief@p"


def test_ensure_creates_and_moves_only_when_absent(tmp_path):
    client = FakeClient([])
    session_id = oc_service.ensure(client, LABEL, tmp_path / "orchestrator")
    assert session_id == "ses_new"
    assert client.calls == ["list", "create", "move"]
    assert client.moved == [("ses_new", tmp_path / "orchestrator")]


def test_ensure_leaves_an_existing_session_alone(tmp_path):
    client = FakeClient([{"id": "ses_old", "title": f"{LABEL}: morning"}])
    session_id = oc_service.ensure(client, LABEL, tmp_path)
    assert session_id == "ses_old"
    assert client.calls == ["list"]


def test_ensure_ignores_sessions_of_other_agents(tmp_path):
    client = FakeClient([{"id": "ses_other", "title": "planner@p: work"}])
    assert oc_service.ensure(client, LABEL, tmp_path) == "ses_new"


def test_ensure_adopts_the_newest_when_two_match(tmp_path):
    client = FakeClient(
        [
            {"id": "ses_b", "title": f"{LABEL}: b"},
            {"id": "ses_a", "title": f"{LABEL}: a"},
        ]
    )
    assert oc_service.ensure(client, LABEL, tmp_path) == "ses_b"


def test_ensure_waits_for_a_server_that_is_not_up_yet(tmp_path):
    client = FakeClient([], ready_after=2)
    assert oc_service.ensure(client, LABEL, tmp_path, wait_seconds=5) == "ses_new"


def test_ensure_reports_a_server_that_never_answers(tmp_path):
    client = FakeClient([], ready_after=99)
    with pytest.raises(RuntimeError):
        oc_service.ensure(client, LABEL, tmp_path, wait_seconds=0)


# --[ 5. health ]--------------------------------------------------------------


def test_health_writes_the_four_fields_and_no_secret(tmp_path):
    state = tmp_path / "state.json"
    client = FakeClient([{"id": "ses_a", "title": f"{LABEL}: a"}])
    ok, failures = oc_service.health(
        lambda: client,
        label=LABEL,
        address="192.0.2.9:4096",
        state_file=state,
        restart=lambda: pytest.fail("must not restart"),
    )
    assert ok is True and failures == 0
    written = json.loads(state.read_text())
    assert set(oc_service.STATE_FIELDS) <= set(written)
    assert SENTINEL not in state.read_text()


def test_health_recreates_a_missing_session(tmp_path):
    state = tmp_path / "state.json"
    client = FakeClient([{"id": "ses_other", "title": "planner@p: work"}])
    ok, _ = oc_service.health(
        lambda: client,
        label=LABEL,
        address="a:1",
        state_file=state,
        restart=lambda: pytest.fail("must not restart"),
        home=tmp_path / "orchestrator",
    )
    assert ok is True
    assert client.calls == ["list", "create", "move"]
    assert json.loads(state.read_text())["session"] == "ses_new"


def test_health_restarts_after_the_second_failure(tmp_path):
    state = tmp_path / "state.json"
    restarts = []

    class Down:
        def list_sessions(self):
            raise RuntimeError("down")

    ok, failures = oc_service.health(
        Down, label=LABEL, address="a:1", state_file=state,
        restart=lambda: restarts.append(1), previous_failures=0,
    )  # fmt: skip
    assert ok is False and failures == 1 and restarts == []
    ok, failures = oc_service.health(
        Down, label=LABEL, address="a:1", state_file=state,
        restart=lambda: restarts.append(1), previous_failures=failures,
    )  # fmt: skip
    assert restarts == [1]
    assert json.loads(state.read_text())["ok"] is False


# --[ 6. install ]-------------------------------------------------------------


def test_install_writes_units_once_and_enables_them(tmp_path, monkeypatch):
    calls = []
    runner = lambda argv, **kw: calls.append(argv)
    fake_instance = SimpleNamespace(
        home=tmp_path / "orchestrator",
        data={"orchestrator": {"id": "orchestrator@agents"}},
    )
    monkeypatch.setattr(oc_service.instance, "current", lambda: fake_instance)

    result = oc_service.install(
        root=tmp_path / "accounts",
        hostname="192.0.2.9",
        opencode_bin="/opt/opencode/bin/opencode",
        unit_dir=tmp_path / "units",
        password=SENTINEL,
        runner=runner,
    )
    assert result["env_created"] is True
    assert set(result["units"].values()) == {True}
    assert (tmp_path / "units" / oc_service.UNIT_NAME).exists()
    assert (tmp_path / "units" / oc_service.HEALTH_TIMER).exists()
    assert (tmp_path / "units" / oc_service.SPEND_TIMER).exists()
    enable = [c for c in calls if "enable" in c]
    assert enable and all("--no-block" in c for c in enable)

    again = oc_service.install(
        root=tmp_path / "accounts",
        hostname="192.0.2.9",
        opencode_bin="/opt/opencode/bin/opencode",
        unit_dir=tmp_path / "units",
        password=SENTINEL,
        runner=runner,
    )
    assert again["env_created"] is False
    assert set(again["units"].values()) == {False}


def test_install_without_a_password_reuses_the_env_file(tmp_path, monkeypatch):
    runner = lambda argv, **kw: None
    fake_instance = SimpleNamespace(
        home=tmp_path / "orchestrator",
        data={"orchestrator": {"id": "orchestrator@agents"}},
    )
    monkeypatch.setattr(oc_service.instance, "current", lambda: fake_instance)
    root = tmp_path / "accounts"
    make_env_file_at = oc_service.env_file(root)
    make_env_file_at.parent.mkdir(parents=True)
    oc_service.write_env_file(make_env_file_at, SENTINEL)
    monkeypatch.setattr(
        oc_service.getpass, "getpass", lambda prompt="": pytest.fail("prompted")
    )
    result = oc_service.install(
        root=root,
        hostname="192.0.2.9",
        opencode_bin="/opt/opencode/bin/opencode",
        unit_dir=tmp_path / "units",
        runner=runner,
    )
    assert result["env_created"] is False
    assert oc_service.read_password(make_env_file_at) == SENTINEL


def test_install_without_the_flag_writes_the_resolved_absolute_path(
    tmp_path, monkeypatch
):
    binary = tmp_path / "versions/2.2.7/opencode"
    fake_instance = SimpleNamespace(
        home=tmp_path / "orchestrator",
        data={"orchestrator": {"id": "orchestrator@agents"}},
        opencode_bin=lambda: binary,
    )
    monkeypatch.setattr(oc_service.instance, "current", lambda: fake_instance)
    oc_service.install(
        root=tmp_path / "accounts",
        hostname="192.0.2.9",
        unit_dir=tmp_path / "units",
        password=SENTINEL,
        runner=lambda argv, **kw: None,
    )
    text = (tmp_path / "units" / oc_service.UNIT_NAME).read_text()
    assert f"--opencode-bin {binary}" in text
    assert "--opencode-bin opencode" not in text


def test_install_refuses_when_no_binary_resolves(tmp_path, monkeypatch):
    fake_instance = SimpleNamespace(
        home=tmp_path / "orchestrator",
        data={"orchestrator": {"id": "orchestrator@agents"}},
        opencode_bin=lambda: None,
    )
    monkeypatch.setattr(oc_service.instance, "current", lambda: fake_instance)
    with pytest.raises(oc_service.instance.InstanceError, match="opencode.bin"):
        oc_service.install(
            root=tmp_path / "accounts",
            hostname="192.0.2.9",
            unit_dir=tmp_path / "units",
            password=SENTINEL,
            runner=lambda argv, **kw: None,
        )
    assert not (tmp_path / "units" / oc_service.UNIT_NAME).exists()


def test_parse_unit_binary_reads_the_pin_from_the_version_directory(tmp_path):
    text = oc_service.render_unit(**unit_kwargs(tmp_path))
    pin, binary = oc_service.parse_unit_binary(text)
    assert binary == "/opt/opencode/bin/opencode"
    assert pin == ""  # "opencode" is not a version, so nothing is pinned


def test_parse_unit_binary_without_a_flag_is_empty():
    assert oc_service.parse_unit_binary("[Service]\n") == ("", "")


def test_the_spend_timer_runs_every_five_minutes():
    service, timer = oc_service.render_spend_units(
        python="/usr/bin/python3", spend="/engine/bin/session_spend.py"
    )
    assert "/engine/bin/session_spend.py" in service
    assert "Type=oneshot" in service
    assert f"OnUnitActiveSec={oc_service.SPEND_TICK_SECONDS}" in timer


def test_org_config_merges_skills_and_keeps_the_mcp_block(tmp_path):
    import json

    import oc_org_config

    path = tmp_path / "opencode.json"
    path.write_text(json.dumps({"mcp": {"servers": {"atlassian": {"type": "remote"}}}}))
    _, changed = oc_org_config.ensure(tmp_path)
    assert changed is True
    data = json.loads(path.read_text())
    assert data["skills"] == [".claude/skills"]
    assert "atlassian" in data["mcp"]["servers"]


def test_org_config_is_idempotent(tmp_path):
    import oc_org_config

    oc_org_config.ensure(tmp_path)
    path, changed = oc_org_config.ensure(tmp_path)
    assert changed is False
    assert oc_org_config.has_skills(path) is True


def test_org_config_prefers_an_existing_jsonc(tmp_path):
    import oc_org_config

    (tmp_path / "opencode.jsonc").write_text("{}")
    assert oc_org_config.config_path(tmp_path).name == "opencode.jsonc"


def test_org_config_leaves_unparsable_text_alone(tmp_path):
    import oc_org_config

    path = tmp_path / "opencode.json"
    path.write_text("{not json")
    _, changed = oc_org_config.ensure(tmp_path)
    assert changed is False
    assert path.read_text() == "{not json"


def test_org_roots_lists_each_org_once(tmp_path):
    import oc_org_config

    root = tmp_path / "repo"
    roster = {"agents": {
        "a@one": {"home": str(root / "one/a")},
        "b@one": {"home": str(root / "one/b")},
        "c@two": {"home": str(root / "two/c")},
    }}  # fmt: skip
    (root / "one/a").mkdir(parents=True)
    (root / "one/b").mkdir(parents=True)
    (root / "two/c").mkdir(parents=True)
    assert [p.name for p in oc_org_config.org_roots(roster, root)] == ["one", "two"]


# --[ 5. persona titles ]------------------------------------------------------
#
# The live-title rename (ledger-identity-hygiene D5). Fake HTTP only; the
# example instance supplies the roster and which orgs opted in.

EXAMPLE_HOME = ENGINE / "instance.example"


def example_roster():
    """(roster agents, orgs that opted in) of the neutral example instance."""
    import instance

    loaded = instance.Instance(EXAMPLE_HOME)
    opted = {org for org in loaded.data.get("orgs", {}) if loaded.persona_titles(org)}
    return loaded.roster["agents"], opted


class RecordingCall:
    def __init__(self, status=200):
        self.status = status
        self.calls = []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        return self.status, {}


def test_rename_session_patches_the_title_on_the_server_route(monkeypatch):
    client = oc_service.ServerClient("127.0.0.1", 1, SENTINEL)
    seen = RecordingCall(200)
    monkeypatch.setattr(client, "_call", seen)
    client.rename_session("ses_1", "planner@acme: J2")
    assert seen.calls == [
        ("PATCH", "/api/session/ses_1", {"title": "planner@acme: J2"})
    ]


def test_rename_session_raises_when_the_server_refuses(monkeypatch):
    client = oc_service.ServerClient("127.0.0.1", 1, SENTINEL)
    monkeypatch.setattr(client, "_call", RecordingCall(404))
    with pytest.raises(RuntimeError, match="404"):
        client.rename_session("ses_gone", "planner@acme: J2")


def test_roster_title_rewrites_only_a_label_of_the_agents_own_org():
    roster = set(example_roster()[0])
    assert oc_service.roster_title("Plan@acme: J2", "planner@acme", roster, set()) == (
        "planner@acme: J2"
    )
    # Already an id, no label, no colon, no agent, or another org's label.
    assert (
        oc_service.roster_title("planner@acme: J2", "planner@acme", roster, set())
        is None
    )
    assert oc_service.roster_title("J2", "planner@acme", roster, set()) is None
    assert oc_service.roster_title("Plan@acme: J2", "", roster, set()) is None
    assert (
        oc_service.roster_title("Plan@personal: J2", "planner@acme", roster, set())
        is None
    )
    # An org that opted in keeps its persona.
    assert (
        oc_service.roster_title(
            "Chief@personal: x", "chief@personal", roster, {"personal"}
        )
        is None
    )


def test_persona_title_renames_takes_the_id_from_the_folder_not_the_title(tmp_path):
    agents, opted = example_roster()
    assert opted == {"personal"}
    planner_home = str(Path("~/repo/acme/planning").expanduser())
    chief_home = str(Path("~/repo/agents/chief").expanduser())
    sessions = [
        {
            "id": "ses_a",
            "title": "Plan@acme: J2",
            "location": {"directory": planner_home},
        },
        {
            "id": "ses_b",
            "title": "planner@acme: J3",
            "location": {"directory": planner_home},
        },
        {
            "id": "ses_c",
            "title": "Chief@personal: x",
            "location": {"directory": chief_home},
        },
        {
            "id": "ses_d",
            "title": "Ghost@acme: y",
            "location": {"directory": str(tmp_path)},
        },
        {
            "id": "ses_e",
            "title": "plain title",
            "location": {"directory": planner_home},
        },
        {"id": "ses_f", "title": "Plan@acme: J4", "location": {}},
    ]
    renames, unplaced = oc_service.persona_title_renames(agents, opted, sessions)
    assert renames == [("ses_a", "planner@acme: J2")]
    assert unplaced == 2  # the ghost in a plain folder, and the folder-less one


def test_persona_title_renames_is_idempotent_once_applied(tmp_path):
    agents, opted = example_roster()
    planner_home = str(Path("~/repo/acme/planning").expanduser())
    sessions = [
        {
            "id": "ses_a",
            "title": "Plan@acme: J2",
            "location": {"directory": planner_home},
        }
    ]
    renames, _ = oc_service.persona_title_renames(agents, opted, sessions)
    for session_id, title in renames:
        for session in sessions:
            if session["id"] == session_id:
                session["title"] = title
    assert oc_service.persona_title_renames(agents, opted, sessions) == ([], 0)


def test_org_mirror_written_when_missing_and_left_when_hand_written(tmp_path):
    import agents_md
    import oc_org_config

    assert oc_org_config.mirror_state(tmp_path) == "none"
    (tmp_path / "CLAUDE.md").write_text("# Org rules\n")
    assert oc_org_config.mirror_state(tmp_path) == "missing"
    _, changed = oc_org_config.ensure_mirror(tmp_path)
    assert changed is True
    text = (tmp_path / "AGENTS.md").read_text()
    assert agents_md.is_generated_mirror(text) and "# Org rules" in text
    assert oc_org_config.ensure_mirror(tmp_path)[1] is False

    (tmp_path / "CLAUDE.md").write_text("# Org rules v2\n")
    assert oc_org_config.mirror_state(tmp_path) == "stale"
    assert oc_org_config.ensure_mirror(tmp_path)[1] is True

    (tmp_path / "AGENTS.md").write_text("# mine\n")
    assert oc_org_config.mirror_state(tmp_path) == "hand-written"
    assert oc_org_config.ensure_mirror(tmp_path)[1] is False
    assert (tmp_path / "AGENTS.md").read_text() == "# mine\n"
