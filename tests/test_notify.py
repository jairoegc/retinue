"""bin/notify.py, its channels and the doctor's notify area (self-notify)."""

import base64
import configparser
import json
import os
import smtplib
import socketserver
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import instance
import notify
import pytest
from doctor_checks.notify import check_notify

SERVER = "http://192.0.2.9:4096"
# Fake credentials, fresh per run: only the fakes below ever see them.
TOKEN = uuid.uuid4().hex
PASSWORD = uuid.uuid4().hex
WEBHOOK = uuid.uuid4().hex
START = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)


# --[ fakes ]-------------------------------------------------------------------


class FakeHTTP:
    """A local HTTP server that records every POST and answers `status`."""

    def __init__(self) -> None:
        self.requests = []
        self.status = 200
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                fake.requests.append((self.path, dict(self.headers), body))
                self.send_response(fake.status)
                self.end_headers()
                self.wfile.write(b"server says something private")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class FakeSMTP:
    """A minimal SMTP server: EHLO, AUTH PLAIN, MAIL, RCPT, DATA, QUIT."""

    def __init__(self) -> None:
        self.messages = []
        self.logins = []
        self.starttls = []
        fake = self

        class Handler(socketserver.StreamRequestHandler):
            def reply(self, line: str) -> None:
                self.wfile.write(line.encode() + b"\r\n")

            def read_data(self) -> str:
                data = []
                while True:
                    part = self.rfile.readline().decode()
                    if part.rstrip("\r\n") == ".":
                        return "".join(data)
                    data.append(part)

            def handle(self):
                self.reply("220 fake ESMTP")
                while True:
                    raw = self.rfile.readline()
                    if not raw:
                        return
                    line = raw.decode().rstrip("\r\n")
                    verb = line.split(" ", 1)[0].upper()
                    if verb == "EHLO":
                        self.reply("250-fake")
                        self.reply("250 AUTH PLAIN")
                    elif verb == "AUTH":
                        plain = base64.b64decode(line.split()[2]).decode()
                        _, user, given = plain.split("\0")
                        fake.logins.append(user)
                        ok = given == PASSWORD
                        self.reply("235 ok" if ok else "535 5.7.8 bad login for you")
                    elif verb == "DATA":
                        self.reply("354 go")
                        fake.messages.append(self.read_data())
                        self.reply("250 queued")
                    elif verb == "QUIT":
                        self.reply("221 bye")
                        return
                    else:
                        self.reply("250 ok")

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def http():
    fake = FakeHTTP()
    yield fake
    fake.close()


@pytest.fixture
def smtp(monkeypatch):
    fake = FakeSMTP()
    # The fake speaks no TLS: STARTTLS is recorded, not negotiated.
    monkeypatch.setattr(
        smtplib.SMTP, "starttls", lambda self, context=None: fake.starttls.append(1)
    )
    yield fake
    fake.close()


# --[ a world ]-----------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


def write_secrets(sections: dict, mode: int = 0o600) -> Path:
    path = Path(os.environ[notify.SECRETS_ENV])
    path.parent.mkdir(parents=True, exist_ok=True)
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_dict(sections)
    with path.open("w") as handle:
        parser.write(handle)
    path.chmod(mode)
    return path


ALL_SECRETS = {
    "ntfy": {"token": TOKEN},
    "email": {"password": PASSWORD},
    "homeassistant": {"webhook_id": WEBHOOK},
}


@pytest.fixture
def world(tmp_path):
    repo = tmp_path / "repo"
    homes = {
        "chief@agents": repo / "agents" / "chief",
        "admin@agents": repo / "agents" / "admin",
        "warden@agents": repo / "agents" / "warden",
        "s@agents": repo / "agents" / "swarm",
        "robot@acme": repo / "acme" / "robot",
    }
    for home in homes.values():
        home.mkdir(parents=True)
    inst = homes["chief@agents"]
    data = {
        "operator": {"name": "Op", "timezone": "UTC"},
        "orgs": {"agents": {}, "acme": {}},
        "repo_root": str(repo),
        "orchestrator": {"id": "chief@agents", "display": "C", "session_prefix": "c"},
        "unit_prefix": "retinue-job",
        "services": {
            "gate": {"agent": "warden@agents", "settings": "x", "delegated_env": "D"},
            "swarm": {"agent": "s@agents", "budget_command": ["true"]},
        },
    }
    roles = {
        "chief@agents": "orchestrator",
        "admin@agents": "planner",
        "warden@agents": "gate",
        "s@agents": "swarm",
        "robot@acme": "developer",
    }
    roster = {
        "agents": {
            a: {"role": roles[a], "home": str(h), "delegable": False}
            for a, h in homes.items()
        },
        "state_files": {},
    }
    (inst / "roster.json").write_text(json.dumps(roster))
    out, clock = [], Clock()

    def make(notify_block=None, cwd=None):
        full = dict(data, notify=notify_block) if notify_block is not None else data
        (inst / "instance.json").write_text(json.dumps(full))
        return notify.Context(
            inst, full, instance.Instance(inst), cwd or tmp_path, clock, SERVER,
            out.append,
        )  # fmt: skip

    write_secrets(ALL_SECRETS)
    return SimpleNamespace(make=make, out=out, clock=clock, inst=inst, homes=homes)


def ntfy_block(http, **extra):
    block = {"enabled": True, "min_level": "info", "server": http.url, "topic": "rt"}
    block.update(extra)
    return block


def email_block(smtp, **extra):
    block = {
        "enabled": True, "min_level": "action", "host": "127.0.0.1",
        "port": smtp.port, "from": "alerts@example.test", "to": "op@example.test",
    }  # fmt: skip
    block.update(extra)
    return block


def send(ctx, *flags):
    return notify.main(["send", *flags], ctx)


def attempts(world):
    return notify.read_attempts(notify.attempts_path(world.inst))


# --[ the command line ]--------------------------------------------------------


@pytest.mark.parametrize(
    "flags",
    [
        ["--to", "someone@example.test"],
        ["--topic", "other"],
        ["--server", "https://evil.test"],
        ["--t", "abbreviated title"],
        ["https://evil.test/topic"],
    ],
)
def test_a_destination_flag_is_refused_and_nothing_sent(world, http, flags):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    with pytest.raises(SystemExit) as exit_:
        send(ctx, "--level", "alert", *flags)
    assert exit_.value.code == 2
    assert http.requests == []
    assert attempts(world) == []


def test_no_channel_configured(world):
    ctx = world.make()
    assert send(ctx, "--level", "alert", "--kind", "check") == notify.EXIT_FAILED
    assert world.out == ["not sent: no channel configured"]


def test_disabled_channels_count_as_none(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http, enabled=False)}})
    assert send(ctx, "--level", "alert") == notify.EXIT_FAILED
    assert world.out == ["not sent: no channel configured"]


def test_loose_secrets_refuse_every_send(world, http):
    path = write_secrets({"ntfy": {}}, mode=0o640)
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    assert send(ctx, "--level", "alert") == notify.EXIT_USAGE
    assert http.requests == []
    assert len(world.out) == 1
    assert str(path) in world.out[0] and "0600" in world.out[0]


def test_loose_secrets_refuse_the_test_too(world, http):
    write_secrets({"ntfy": {}}, mode=0o604)
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    assert notify.main(["test", "ntfy"], ctx) == notify.EXIT_USAGE
    assert http.requests == []


def test_channels_and_status_print_no_secrets_or_bodies(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    send(ctx, "--level", "info", "--kind", "check", "--id", "disk", "--body", "B0DY")
    world.out.clear()
    notify.main(["channels"], ctx)
    assert world.out == ["ntfy enabled min_level=info"]
    world.out.clear()
    notify.main(["status"], ctx)
    text = "\n".join(world.out)
    assert "ntfy" in text and "sent" in text and "disk" in text
    assert "B0DY" not in text and TOKEN not in text
    assert "B0DY" not in notify.attempts_path(world.inst).read_text()


# --[ ntfy ]--------------------------------------------------------------------


def test_ntfy_carries_title_priority_click_tags_and_token(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    code = send(
        ctx, "--level", "alert", "--kind", "check", "--id", "disk",
        "--verdict", "NOTIFY", "--link", f"{SERVER}/session/ses_1",
    )  # fmt: skip
    assert code == notify.EXIT_SENT
    assert world.out == ["ntfy sent"]
    path, headers, _ = http.requests[0]
    assert path == "/rt"
    assert headers["Title"] == "Check disk: NOTIFY"
    assert headers["Priority"] == "5"
    assert headers["Click"] == f"{SERVER}/session/ses_1"
    assert headers["Tags"] == "alert,check"
    assert headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    "link", ["https://evil.test/x", f"{SERVER}.evil.test/x", f"{SERVER}@evil.test"]
)
def test_a_link_outside_the_server_is_dropped(world, http, link):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    assert send(ctx, "--level", "info", "--link", link) == notify.EXIT_SENT
    assert "Click" not in http.requests[0][1]
    assert world.out[0].startswith("link dropped")
    assert attempts(world)[-1]["link_dropped"] is True


def test_ntfy_without_token_sends_no_authorization(world, http):
    write_secrets({"email": {}})
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    send(ctx, "--level", "action")
    assert "Authorization" not in http.requests[0][1]
    assert http.requests[0][1]["Priority"] == "4"


def test_a_non_latin1_title_is_rfc2047_encoded(world, http):
    ctx = world.make(
        {
            "channels": {"ntfy": ntfy_block(http)},
            "approvals": {"agents": {"ntfy": ["personal"]}},
        }
    )
    send(ctx, "--level", "info", "--agent", "admin@agents", "--title", "Lista ✓")
    title = http.requests[0][1]["Title"]
    assert title.startswith("=?UTF-8?B?")
    assert base64.b64decode(title[10:-2]).decode() == "Lista ✓"


# --[ levels ]------------------------------------------------------------------


def test_info_goes_only_to_channels_that_take_it(world, http, smtp):
    ctx = world.make(
        {"channels": {"ntfy": ntfy_block(http), "email": email_block(smtp)}}
    )
    assert send(ctx, "--level", "info", "--kind", "dev-task") == notify.EXIT_SENT
    assert world.out == ["ntfy sent"]
    assert len(http.requests) == 1 and smtp.messages == []


def test_alert_goes_to_every_enabled_channel(world, http, smtp):
    ha = {"enabled": True, "min_level": "alert", "base": http.url}
    ctx = world.make(
        {
            "channels": {
                "ntfy": ntfy_block(http),
                "email": email_block(smtp),
                "homeassistant": ha,
            }
        }
    )
    assert send(ctx, "--level", "alert", "--kind", "escalation") == notify.EXIT_SENT
    assert world.out == ["ntfy sent", "email sent", "homeassistant sent"]
    assert len(smtp.messages) == 1


def test_a_level_below_every_channel_is_held_not_failed(world, smtp):
    ctx = world.make({"channels": {"email": email_block(smtp)}})
    assert send(ctx, "--level", "info") == notify.EXIT_HELD
    assert world.out == ["not sent: no enabled channel takes level info"]


# --[ the content rule ]--------------------------------------------------------


def test_a_company_escalation_carries_pointers_only(world, http):
    ctx = world.make(
        {
            "channels": {"ntfy": ntfy_block(http)},
            "approvals": {"agents": {"ntfy": ["personal", "internal"]}},
        }
    )
    send(
        ctx, "--level", "alert", "--kind", "escalation", "--id", "t-32",
        "--agent", "robot@acme", "--title", "Robot 7 lost", "--body", "the plan",
        "--link", f"{SERVER}/s/ses_9",
    )  # fmt: skip
    _, headers, body = http.requests[0]
    assert headers["Title"] == "Escalation from robot@acme, t-32"
    assert body.decode() == "Escalation from robot@acme, t-32"
    assert headers["Click"] == f"{SERVER}/s/ses_9"


def test_an_approved_personal_routine_carries_its_text_cut(world, http):
    ctx = world.make(
        {
            "channels": {"ntfy": ntfy_block(http)},
            "approvals": {"agents": {"ntfy": ["personal"]}},
        }
    )
    send(
        ctx, "--level", "action", "--kind", "routine", "--id", "chores",
        "--agent", "admin@agents", "--title", "Chores list", "--body", "x" * 400,
    )  # fmt: skip
    _, headers, body = http.requests[0]
    assert headers["Title"] == "Chores list"
    assert len(body.decode()) == notify.BODY_MAX


def test_each_channel_decides_on_its_own(world, http, smtp):
    ctx = world.make(
        {
            "channels": {"ntfy": ntfy_block(http), "email": email_block(smtp)},
            "approvals": {"agents": {"ntfy": ["personal"]}},
        }
    )
    send(ctx, "--level", "alert", "--kind", "routine", "--agent", "admin@agents",
         "--body", "Comprar cloro")  # fmt: skip
    assert http.requests[0][2].decode() == "Comprar cloro"
    assert "Comprar cloro" not in smtp.messages[0]


def test_the_org_comes_from_the_folder_when_the_agent_is_unknown(world, http):
    block = {
        "channels": {"ntfy": ntfy_block(http)},
        "approvals": {"agents": {"ntfy": ["personal"]}},
    }
    ctx = world.make(block, cwd=world.homes["admin@agents"])
    send(
        ctx,
        "--level",
        "info",
        "--id",
        "1",
        "--agent",
        "made-up@agents",
        "--body",
        "hola",
    )
    ctx = world.make(block, cwd=world.homes["robot@acme"])
    send(
        ctx,
        "--level",
        "info",
        "--id",
        "2",
        "--agent",
        "made-up@agents",
        "--body",
        "hola",
    )
    assert http.requests[0][2].decode() == "hola"
    assert http.requests[1][2].decode() != "hola"


def test_naming_another_orgs_agent_from_a_company_folder_gets_pointers(world, http):
    block = {
        "channels": {"ntfy": ntfy_block(http)},
        "approvals": {"agents": {"ntfy": ["personal"]}},
    }
    ctx = world.make(block, cwd=world.homes["robot@acme"])
    send(ctx, "--level", "info", "--kind", "check", "--agent", "admin@agents",
         "--title", "leak", "--body", "hola")  # fmt: skip
    _, headers, body = http.requests[0]
    assert body.decode() != "hola"
    assert headers["Title"] != "leak"


def test_an_unknown_org_gets_pointers_only(world, http, tmp_path):
    block = {
        "channels": {"ntfy": ntfy_block(http)},
        "approvals": {"agents": {"ntfy": ["personal"]}},
    }
    ctx = world.make(block, cwd=tmp_path)
    send(ctx, "--level", "info", "--kind", "check", "--body", "hola")
    assert http.requests[0][2].decode() == "Check"


def test_secret_class_is_never_approved(monkeypatch):
    monkeypatch.setattr(notify, "default_class", lambda org: notify.SECRET_CLASS)
    settings = notify.Settings({}, {"agents": {"ntfy": ["secret"]}}, 10, 10)
    assert not notify.body_allowed(settings, "agents", "ntfy")


def test_a_star_approval_covers_every_org():
    settings = notify.Settings({}, {"*": {"ntfy": ["personal", "internal"]}}, 10, 10)
    assert notify.body_allowed(settings, "agents", "ntfy")
    assert notify.body_allowed(settings, "acme", "ntfy")
    assert not notify.body_allowed(settings, "acme", "email")


def test_a_named_org_overrides_the_star_approval():
    settings = notify.Settings(
        {}, {"*": {"ntfy": ["personal", "internal"]}, "acme": {"ntfy": []}}, 10, 10
    )
    assert notify.body_allowed(settings, "agents", "ntfy")
    assert not notify.body_allowed(settings, "acme", "ntfy")


def test_control_characters_are_stripped_and_the_title_capped():
    assert notify.clean("a\x1b[31mb\nc\u202ed", 80) == "a[31mb cd"
    assert len(notify.clean("t" * 200, notify.TITLE_MAX)) == notify.TITLE_MAX
    assert notify.clean("one\ntwo\x07", 300, keep_newlines=True) == "one\ntwo"


def test_pointers_cannot_carry_free_text(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    send(ctx, "--level", "info", "--kind", "check", "--id", "disk is full of photos")
    assert http.requests[0][1]["Title"] == "Check diskisfullofphotos"


# --[ rate limit and dedupe ]---------------------------------------------------


def test_a_looping_check_is_limited_and_the_next_says_how_many(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    for n in range(30):
        send(ctx, "--level", "action", "--kind", "check", "--id", f"loop-{n}")
    assert len(http.requests) == 10
    outcomes = [a["outcome"] for a in attempts(world)]
    assert outcomes.count("sent") == 10 and outcomes.count("limited") == 20
    world.clock.now = START + timedelta(hours=1, minutes=1)
    send(ctx, "--level", "action", "--kind", "check", "--id", "loop-30")
    assert http.requests[-1][1]["Title"] == "Check loop-30 (20 held back)"
    send(ctx, "--level", "action", "--kind", "check", "--id", "loop-31")
    assert http.requests[-1][1]["Title"] == "Check loop-31"


def test_the_rate_is_configurable(world, http):
    block = {"channels": {"ntfy": ntfy_block(http)}, "rate": {"per_hour": 2}}
    ctx = world.make(block)
    codes = [send(ctx, "--level", "info", "--id", f"i{n}") for n in range(3)]
    assert codes == [0, 0, notify.EXIT_HELD]
    assert world.out[-1] == "ntfy limited"


def test_an_identical_notification_is_deduped_for_ten_minutes(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    flags = [
        "--level",
        "alert",
        "--kind",
        "check",
        "--id",
        "disk",
        "--verdict",
        "NOTIFY",
    ]
    send(ctx, *flags)
    world.clock.now = START + timedelta(minutes=9)
    assert send(ctx, *flags) == notify.EXIT_HELD
    assert world.out[-1] == "ntfy deduped"
    send(ctx, "--level", "alert", "--kind", "check", "--id", "disk", "--verdict", "OK")
    world.clock.now = START + timedelta(minutes=11)
    send(ctx, *flags)
    assert len(http.requests) == 3
    assert attempts(world)[1]["outcome"] == "deduped"


# --[ fall-through and records ]------------------------------------------------


def test_a_failing_channel_does_not_stop_the_others(world, http, smtp):
    http.status = 500
    ctx = world.make(
        {"channels": {"ntfy": ntfy_block(http), "email": email_block(smtp)}}
    )
    assert send(ctx, "--level", "alert", "--kind", "escalation") == notify.EXIT_SENT
    assert world.out == ["ntfy failed HTTPError", "email sent"]
    records = attempts(world)
    assert [(r["channel"], r["outcome"], r["error"]) for r in records] == [
        ("ntfy", "failed", "HTTPError"),
        ("email", "sent", ""),
    ]
    assert set(records[0]) >= {"time", "channel", "level", "kind", "id", "outcome"}


def test_an_unreachable_server_fails_with_its_type_only(world):
    block = {"enabled": True, "server": "http://127.0.0.1:9", "topic": "x"}
    ctx = world.make({"channels": {"ntfy": block}})
    assert send(ctx, "--level", "alert") == notify.EXIT_FAILED
    assert world.out == ["ntfy failed URLError"]


# --[ email ]-------------------------------------------------------------------


def test_email_logs_in_as_from_over_starttls(world, smtp):
    ctx = world.make({"channels": {"email": email_block(smtp)}})
    send(ctx, "--level", "alert", "--kind", "escalation", "--id", "t-1",
         "--agent", "admin@agents")  # fmt: skip
    assert world.out == ["email sent"]
    assert smtp.starttls == [1]
    assert smtp.logins == ["alerts@example.test"]
    message = smtp.messages[0]
    assert "From: alerts@example.test" in message
    assert "To: op@example.test" in message
    assert "Subject: Escalation from admin@agents, t-1" in message


def test_email_uses_the_user_setting_for_login(world, smtp):
    ctx = world.make({"channels": {"email": email_block(smtp, user="box")}})
    send(ctx, "--level", "alert")
    assert smtp.logins == ["box"]


def test_email_auth_failure_prints_the_type_only(world, smtp):
    write_secrets({"email": {"password": uuid.uuid4().hex}})
    ctx = world.make({"channels": {"email": email_block(smtp)}})
    assert notify.main(["test", "email"], ctx) == notify.EXIT_FAILED
    assert world.out == ["email failed SMTPAuthenticationError"]
    world.out.clear()
    assert send(ctx, "--level", "alert") == notify.EXIT_FAILED
    assert world.out == ["email failed SMTPAuthenticationError"]
    assert smtp.messages == []


def test_port_465_uses_implicit_tls(world, smtp, monkeypatch):
    used = []

    class FakeSSL(smtplib.SMTP):
        def __init__(self, host, port, timeout, context):
            used.append((port, context is not None))
            super().__init__(host, smtp.port, timeout=timeout)

    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSSL)
    ctx = world.make({"channels": {"email": email_block(smtp, port=465)}})
    assert send(ctx, "--level", "alert") == notify.EXIT_SENT
    assert used == [(465, True)]
    assert smtp.starttls == []


def test_the_operator_tests_one_channel_by_hand(world, http, smtp):
    ctx = world.make(
        {
            "channels": {
                "ntfy": ntfy_block(http),
                "email": email_block(smtp, enabled=False),
            }
        }
    )
    assert notify.main(["test", "email"], ctx) == notify.EXIT_SENT
    assert world.out == ["email sent"]
    assert http.requests == []
    assert "Subject: Retinue notification test" in smtp.messages[0]


def test_testing_an_unconfigured_channel_says_so(world):
    ctx = world.make({"channels": {}})
    assert notify.main(["test", "homeassistant"], ctx) == notify.EXIT_FAILED
    assert world.out == ["not sent: homeassistant is not in notify.channels"]


# --[ Home Assistant ]----------------------------------------------------------


def test_home_assistant_gets_the_event_without_a_body(world, http):
    ha = {"enabled": True, "min_level": "alert", "base": http.url + "/"}
    ctx = world.make(
        {
            "channels": {"homeassistant": ha},
            "approvals": {"agents": {"homeassistant": ["personal"]}},
        }
    )
    send(
        ctx, "--level", "alert", "--kind", "check", "--id", "door", "--verdict",
        "NOTIFY", "--agent", "admin@agents", "--body", "the text",
    )  # fmt: skip
    path, _, body = http.requests[0]
    assert path == f"/api/webhook/{WEBHOOK}"
    assert json.loads(body) == {
        "level": "alert", "kind": "check", "id": "door", "verdict": "NOTIFY",
        "agent": "admin@agents", "title": "Check from admin@agents, door: NOTIFY",
        "link": "",
    }  # fmt: skip


def test_home_assistant_without_a_webhook_fails(world, http):
    write_secrets({"ntfy": {}})
    ha = {"enabled": True, "base": http.url}
    ctx = world.make({"channels": {"homeassistant": ha}})
    assert send(ctx, "--level", "alert") == notify.EXIT_FAILED
    assert world.out == ["homeassistant failed MissingSetting"]
    assert http.requests == []


# --[ settings ]----------------------------------------------------------------


@pytest.mark.parametrize(
    "block",
    [
        {"channels": {"pager": {}}},
        {"channels": {"ntfy": {"min_level": "loud"}}},
        {"channels": {"ntfy": {}}, "rate": {"per_hour": 0}},
    ],
)
def test_bad_settings_are_refused(block):
    with pytest.raises(notify.NotifyError):
        notify.read_settings({"notify": block})


# --[ doctor ]------------------------------------------------------------------


def doctor_ctx(world, block, tmp_path):
    ctx = world.make(block)
    return SimpleNamespace(
        loaded=ctx.loaded, home=world.inst, state_dir=tmp_path / "no-state"
    )


def test_doctor_reports_no_channel(world, tmp_path):
    for block in (None, {"channels": {"ntfy": {"enabled": False}}}):
        results = check_notify(doctor_ctx(world, block, tmp_path))
        assert [r.status for r in results] == ["amber"]
        assert results[0].evidence.startswith("no notification channel configured")


def test_doctor_is_green_with_a_channel_and_a_tight_file(world, http, tmp_path):
    block = {"channels": {"ntfy": ntfy_block(http)}}
    assert [r.status for r in check_notify(doctor_ctx(world, block, tmp_path))] == [
        "green"
    ]


def test_doctor_reports_loose_and_missing_secrets(world, http, tmp_path):
    block = {"channels": {"ntfy": ntfy_block(http)}}
    path = write_secrets({"ntfy": {}}, mode=0o644)
    results = check_notify(doctor_ctx(world, block, tmp_path))
    assert results[0].status == "red" and str(path) in results[0].evidence
    path.unlink()
    results = check_notify(doctor_ctx(world, block, tmp_path))
    assert results[0].status == "amber" and "missing" in results[0].evidence


def test_doctor_reports_three_failures_in_a_row(world, http, tmp_path):
    http.status = 503
    block = {"channels": {"ntfy": ntfy_block(http)}}
    ctx = world.make(block)

    def statuses():
        return [r.status for r in check_notify(doctor_ctx(world, block, tmp_path))]

    for n in range(2):
        send(ctx, "--level", "info", "--id", f"f{n}")
    assert statuses() == ["green"]
    send(ctx, "--level", "info", "--id", "f2")
    results = check_notify(doctor_ctx(world, block, tmp_path))
    assert [(r.status, r.evidence) for r in results] == [
        ("red", "ntfy: the last 3 attempts failed")
    ]
    http.status = 200
    assert notify.main(["test", "ntfy"], ctx) == notify.EXIT_SENT
    assert statuses() == ["green"]


def test_doctor_is_quiet_about_a_disabled_failing_channel(world, http, tmp_path):
    http.status = 503
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    for n in range(3):
        send(ctx, "--level", "info", "--id", f"f{n}")
    off = {
        "channels": {
            "ntfy": ntfy_block(http, enabled=False),
            "homeassistant": {"enabled": True, "base": "http://ha.test"},
        }
    }
    assert [r.status for r in check_notify(doctor_ctx(world, off, tmp_path))] == [
        "green"
    ]


# --[ engine callers (group 5) ]------------------------------------------------

# The real helpers, kept at import, before conftest's autouse fake replaces them.
REAL_NOTIFY = notify.notify
REAL_SPAWN_SEND = notify.spawn_send


def test_no_link_template_means_no_link():
    assert notify.session_link({}, SERVER, "ses_1") == ""
    assert notify.session_link({"notify": {"link": ""}}, SERVER, "ses_1") == ""


def test_the_link_template_fills_server_session_and_directory():
    data = {"notify": {"link": "{server}/{directory_b64}/session/{session}"}}
    link = notify.session_link(data, SERVER + "/", "ses_1", "/srv/x")
    encoded = base64.urlsafe_b64encode(b"/srv/x").decode().rstrip("=")
    assert link == f"{SERVER}/{encoded}/session/ses_1"


def test_a_link_template_pointing_elsewhere_is_dropped():
    data = {"notify": {"link": "https://evil.test/{session}"}}
    assert notify.session_link(data, SERVER, "ses_1") == ""


FRONT = "http://100.64.0.1:3773"
FRONT_DATA = {"notify": {"front_end": {"address": FRONT + "/", "environment": "env 1"}}}


def test_a_known_thread_links_to_the_front_end_thread(monkeypatch):
    import front_end

    monkeypatch.setattr(front_end, "thread_of", lambda s: {"ses_1": "mcp:ab-12"}.get(s))
    link = notify.session_link(FRONT_DATA, SERVER, "ses_1")
    # The web route drops the CLI's `mcp:` prefix (probe 1.2: the address
    # bar shows the bare uuid).
    assert link == f"{FRONT}/env%201/ab-12"
    assert notify.link_ok(link, SERVER, FRONT_DATA)


def test_an_unknown_thread_links_to_the_front_end(monkeypatch):
    import front_end

    monkeypatch.setattr(front_end, "thread_of", lambda s: None)
    assert notify.session_link(FRONT_DATA, SERVER, "ses_2") == FRONT
    # The front-end wins over the template, and needs no server.
    data = {"notify": {**FRONT_DATA["notify"], "link": "{server}/session/{session}"}}
    assert notify.session_link(data, None, "ses_2") == FRONT


def test_a_thread_id_without_a_prefix_is_used_as_it_is():
    assert notify.web_thread_id("mcp:ab-12") == "ab-12"
    assert notify.web_thread_id("ab-12") == "ab-12"


def test_a_link_to_another_host_is_dropped_with_a_front_end_set(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}, **FRONT_DATA["notify"]})
    send(ctx, "--level", "info", "--link", f"{FRONT}.evil.test/x")
    assert "Click" not in http.requests[0][1]
    assert world.out[0].startswith("link dropped")
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}, **FRONT_DATA["notify"]})
    send(ctx, "--level", "info", "--kind", "check", "--link", f"{FRONT}/env/mcp%3Ax")
    assert http.requests[1][1]["Click"] == f"{FRONT}/env/mcp%3Ax"


def test_a_devtask_notification_links_to_its_session_thread(world, http, monkeypatch):
    import front_end

    monkeypatch.setattr(front_end, "thread_of", lambda s: {"ses_9": "mcp:t9"}.get(s))
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}, **FRONT_DATA["notify"]})
    registry = notify.state_paths.state_path(ctx.home, notify.DEVTASKS)
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps({"T-1": {"session_id": "ses_9"}, "T-2": {}}))
    send(
        ctx, "--level", "info", "--kind", "devtask", "--id", "T-1", "--verdict", "done"
    )
    assert http.requests[0][1]["Click"] == f"{FRONT}/env%201/t9"
    # A task with no session, or an unknown one, sends with no link.
    send(
        ctx, "--level", "info", "--kind", "devtask", "--id", "T-2", "--verdict", "done"
    )
    send(
        ctx, "--level", "info", "--kind", "devtask", "--id", "T-3", "--verdict", "done"
    )
    assert all("Click" not in r[1] for r in http.requests[1:])
    assert len(http.requests) == 3


def test_a_missing_devtask_registry_gives_no_session(tmp_path):
    assert notify.devtask_session(tmp_path, "T-1") == ""


@pytest.mark.parametrize(
    "front",
    [
        {"address": "ftp://x"},
        {"address": 3},
        "http://x",
        {"address": "http://x", "environment": 1},
    ],
)
def test_a_bad_front_end_block_is_refused(front):
    with pytest.raises(notify.NotifyError, match="front_end"):
        notify.read_settings({"notify": {"front_end": front}})


def test_engine_notify_sends_in_process_and_summarizes(world, http):
    ctx = world.make({"channels": {"ntfy": ntfy_block(http)}})
    outcome = REAL_NOTIFY("action", kind="check", id="j-1", verdict="NOTIFY", ctx=ctx)
    assert outcome == notify.Outcome(True, "sent (ntfy)")
    assert len(http.requests) == 1
    assert world.out == []  # the caller's record, not the console


def test_engine_notify_never_raises(world):
    ctx = world.make({"channels": {}})
    assert REAL_NOTIFY("loud", ctx=ctx).sent is False
    outcome = REAL_NOTIFY("action", kind="check", id="j-1", ctx=ctx)
    assert outcome.sent is False and outcome.note.startswith("not sent: ")


def test_prompt_command_names_the_engine_notifier_and_skips_empty_pointers():
    line = notify.prompt_command(
        "info", kind="devtask", id="repo:feat-x", agent="", verdict="done"
    )
    assert line.startswith("python3 ")
    assert (
        "bin/notify.py send --level info --kind devtask --id repo:feat-x --verdict done"
        in line
    )
    assert "--agent" not in line


def test_spawn_send_is_detached_and_never_raises():
    seen = []

    def popen(argv, **kw):
        seen.append((argv, kw))

    assert (
        REAL_SPAWN_SEND("alert", popen=popen, kind="escalation", id="t-3") == "started"
    )
    argv, kw = seen[0]
    assert (
        argv[-6:]
        == ["send", "--level", "alert", "--kind", "escalation", "--id", "t-3"][-6:]
    )
    assert kw["start_new_session"] is True

    def broken(argv, **kw):
        raise OSError("no python")

    assert REAL_SPAWN_SEND("alert", popen=broken) == "not started: OSError"
