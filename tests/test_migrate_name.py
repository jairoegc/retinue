# migrate_name: a whole fake machine under a temp HOME, moved from an old
# product name to the current one and back. systemctl is a recorder.

import json
import subprocess
from pathlib import Path

import migrate_name
import product
import pytest

OLD = "warren"
NEW = product.NAME


class Recorder:
    def __init__(self, enabled=(), active=()):
        self.calls = []
        self.enabled, self.active = set(enabled), set(active)

    def __call__(self, args):
        self.calls.append(args)
        verb, *rest = args
        out = ""
        if verb == "is-enabled":
            out = "enabled" if rest[0] in self.enabled else "static"
        if verb == "is-active":
            out = "active" if rest[0] in self.active else "inactive"
        return subprocess.CompletedProcess(args, 0, out + "\n", "")


@pytest.fixture
def machine(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    systemd = home / ".config/systemd/user"
    monkeypatch.setattr(migrate_name, "SYSTEMD_DIR", systemd)
    monkeypatch.setattr(migrate_name, "inside_units", lambda units: None)
    engine = f"{home}/repo/agents/{OLD}"
    inst = home / "repo/agents/mine"
    agent = home / "repo/agents/warden"
    for d in (
        systemd,
        inst / "prompts",
        agent,
        home / ".local/state" / OLD,
        home / ".local/share" / OLD / "opencode" / f"server-{OLD}" / "config",
    ):
        d.mkdir(parents=True, exist_ok=True)
    (home / ".config" / OLD).mkdir(parents=True)
    (home / ".config" / OLD / "instance").symlink_to(inst)
    (inst / "instance.json").write_text(json.dumps({
        "unit_prefix": f"{OLD}-job",
        "services": {"gate": {"agent": "gate@mine", "delegated_env": f"{OLD.upper()}_DELEGATED"}},
        "orgs": {"acme": {"lifecycle": {"context_repo": "rules", "onboarding": "onb"}}},
    }, indent=2) + "\n")  # fmt: skip
    (inst / "roster.json").write_text(
        json.dumps({"agents": {"gate@mine": {"home": str(agent)}}})
    )
    (inst / "CLAUDE.md").write_text(f"Use {OLD}_spawn; the engine is {engine}.\n")
    (agent / "CLAUDE.md").write_text(f"Post with {OLD}_message.\n")
    (home / ".local/state" / OLD / "mailbox.sqlite3").write_text("db")
    server = home / ".local/share" / OLD / "opencode" / f"server-{OLD}"
    (server / "server.env").write_text(f"{OLD.upper()}_AGENT=x\n")
    (server / "config/opencode.json").write_text(
        json.dumps({"tools": [f"{OLD}_close"]})
    )
    (systemd / f"{OLD}-opencode.service").write_text(
        f"[Unit]\nDescription={OLD} server\n[Service]\n"
        f"EnvironmentFile={home}/.local/share/{OLD}/opencode/server-{OLD}/server.env\n"
        f"ExecStart=/usr/bin/python3 {engine}/bin/oc_serve.py\n"
    )
    (systemd / f"{OLD}-job@.service").write_text(
        f"ExecStart={engine}/bin/schedule.py run %i\n"
    )
    (systemd / f"{OLD}-job-x.timer").write_text(f"[Timer]\nUnit={OLD}-job@x.service\n")
    return home, inst, agent, engine


def snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*"))
            if p.is_file() and not p.is_symlink() and "migrations" not in p.parts}  # fmt: skip


def test_rewrite_touches_identifiers_and_never_the_checkout_path():
    text = (f"{OLD.upper()}_AGENT {OLD}_spawn {OLD}-pulse.service ~/.config/{OLD}/x "
            f"~/.local/state/{OLD} server-{OLD} ~/repo/agents/{OLD}/bin/x.py {OLD}_other")  # fmt: skip
    assert migrate_name.rewrite(text, OLD, NEW) == (
        f"{NEW.upper()}_AGENT {NEW}_spawn {NEW}-pulse.service ~/.config/{NEW}/x "
        f"~/.local/state/{NEW} server-{NEW} ~/repo/agents/{OLD}/bin/x.py {OLD}_other"
    )


def test_plan_changes_nothing(machine):
    home, *_ = machine
    before = snapshot(home)
    assert migrate_name.main(["plan", "--from", OLD], run=Recorder()) == 0
    assert snapshot(home) == before
    saved = home / ".local/state" / OLD / "migrations" / f"name-from-{OLD}.json"
    plan = json.loads(saved.read_text())
    assert plan["units"] == sorted([f"{OLD}-job-x.timer", f"{OLD}-job@.service",
                                    f"{OLD}-opencode.service"])  # fmt: skip
    assert len(plan["onboarding"]) == 1


def test_apply_moves_the_machine_and_reverse_restores_it(machine):
    home, inst, agent, engine = machine
    before = snapshot(home)
    before_instance = json.loads((inst / "instance.json").read_text())
    runner = Recorder(enabled={f"{OLD}-opencode.service", f"{OLD}-job-x.timer"},
                      active={f"{OLD}-opencode.service", f"{OLD}-job-x.timer"})  # fmt: skip
    assert migrate_name.main(["plan", "--from", OLD], run=runner) == 0
    assert migrate_name.main(["apply", "--from", OLD], run=runner) == 0

    systemd = home / ".config/systemd/user"
    assert sorted(p.name for p in systemd.iterdir()) == sorted(
        [f"{NEW}-opencode.service", f"{NEW}-job@.service", f"{NEW}-job-x.timer"]
    )
    unit = (systemd / f"{NEW}-opencode.service").read_text()
    assert f".local/share/{NEW}/opencode/server-{NEW}/server.env" in unit
    assert f"{engine}/bin/oc_serve.py" in unit  # the checkout keeps its name
    assert f"Unit={NEW}-job@x.service" in (systemd / f"{NEW}-job-x.timer").read_text()
    assert ["stop", f"{OLD}-opencode.service"] in runner.calls
    assert ["start", f"{NEW}-opencode.service"] in runner.calls
    assert ["enable", f"{NEW}-job-x.timer"] in runner.calls
    assert not any(c[0] == "start" and "@" in c[1] for c in runner.calls)

    assert (home / ".local/state" / NEW / "mailbox.sqlite3").read_text() == "db"
    assert not (home / ".local/state" / OLD).exists()
    assert (home / ".config" / NEW / "instance").resolve() == inst
    server = home / ".local/share" / NEW / "opencode" / f"server-{NEW}"
    assert (server / "server.env").read_text() == f"{NEW.upper()}_AGENT=x\n"
    assert f"{NEW}_close" in (server / "config/opencode.json").read_text()
    data = json.loads((inst / "instance.json").read_text())
    assert data["services"]["gate"]["delegated_env"] == f"{NEW.upper()}_DELEGATED"
    assert data["unit_prefix"] == f"{NEW}-job"
    assert data["orgs"]["acme"] == {"onboarding": {"skill": "onb", "source": "rules"}}
    assert (
        inst / "CLAUDE.md"
    ).read_text() == f"Use {NEW}_spawn; the engine is {engine}.\n"
    assert (agent / "CLAUDE.md").read_text() == f"Post with {NEW}_message.\n"

    assert migrate_name.main(["reverse", "--from", OLD], run=Recorder()) == 0
    after = snapshot(home)
    assert json.loads(after.pop("repo/agents/mine/instance.json")) == before_instance
    before.pop("repo/agents/mine/instance.json")
    assert after == before


def test_apply_refuses_inside_a_unit_it_stops(machine, monkeypatch):
    home, *_ = machine
    monkeypatch.setattr(migrate_name, "inside_units",
                        lambda units: f"{OLD}-opencode.service")  # fmt: skip
    assert migrate_name.main(["plan", "--from", OLD], run=Recorder()) == 0
    before = snapshot(home)
    assert migrate_name.main(["apply", "--from", OLD], run=Recorder()) == 1
    assert snapshot(home) == before


def test_inside_units_reads_the_cgroup(tmp_path):
    cgroup = tmp_path / "cgroup"
    cgroup.write_text(f"0::/user.slice/app.slice/{OLD}-opencode.service\n")
    assert (
        migrate_name.inside_units([f"{OLD}-opencode.service"], cgroup)
        == f"{OLD}-opencode.service"
    )
    assert migrate_name.inside_units([f"{OLD}-pulse.service"], cgroup) is None


def test_the_current_name_is_refused_as_old(machine):
    assert migrate_name.main(["plan", "--from", NEW], run=Recorder()) == 1
