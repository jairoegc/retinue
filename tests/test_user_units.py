# ----------------------------------------------------------------------------
#  FILE     test_user_units.py
#  PURPOSE  The unit installers: the spend timer and mail delivery.
#  PART OF  retinue
# ----------------------------------------------------------------------------
from types import SimpleNamespace

import instance
import mail_deliver
import session_spend
import user_units


def test_write_if_changed_is_idempotent(tmp_path):
    path = tmp_path / "unit"
    assert user_units.write_if_changed(path, "one\n") is True
    assert user_units.write_if_changed(path, "one\n") is False
    assert user_units.write_if_changed(path, "two\n") is True


def installed(monkeypatch, tmp_path):
    monkeypatch.setattr(instance, "engine_dir", lambda home: tmp_path / "engine")
    calls = []
    return calls, lambda argv, **kwargs: calls.append(argv[2:])


def test_the_spend_timer_is_installed_and_enabled(monkeypatch, tmp_path):
    calls, run = installed(monkeypatch, tmp_path)
    fake = SimpleNamespace(home=tmp_path)
    monkeypatch.setattr(instance, "current", lambda: fake)

    changed = session_spend.install(tmp_path / "units", run)

    assert all(changed.values())
    service = (tmp_path / "units" / session_spend.SERVICE_UNIT).read_text()
    timer = (tmp_path / "units" / session_spend.TIMER_UNIT).read_text()
    assert f"{tmp_path}/engine/bin/session_spend.py" in service
    assert "Type=oneshot" in service
    assert f"OnUnitActiveSec={session_spend.TICK_SECONDS}" in timer
    assert calls == [
        ["daemon-reload"],
        ["enable", "--now", "--no-block", session_spend.TIMER_UNIT],
    ]
    assert not any(session_spend.install(tmp_path / "units", run).values())


def test_delivery_is_installed_with_its_timer_and_path(monkeypatch, tmp_path):
    calls, run = installed(monkeypatch, tmp_path)
    fake = SimpleNamespace(home=tmp_path, unit_prefix=lambda: "acme")

    changed = mail_deliver.install(fake, tmp_path / "units", run)

    assert sorted(changed) == [
        "acme-mail.path",
        "acme-mail.service",
        "acme-mail.timer",
    ]
    service = (tmp_path / "units/acme-mail.service").read_text()
    assert f"{tmp_path}/engine/bin/mail_deliver.py run" in service
    assert calls[-1] == [
        "enable",
        "--now",
        "--no-block",
        "acme-mail.timer",
        "acme-mail.path",
    ]


def test_the_spend_install_verb_installs(monkeypatch, capsys):
    monkeypatch.setattr(session_spend, "install", lambda: {"a.timer": True})
    assert session_spend.main(["install"]) == 0
    assert "a.timer" in capsys.readouterr().out
