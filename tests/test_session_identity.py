# ----------------------------------------------------------------------------
#  FILE     test_session_identity.py
#  PURPOSE  Prove the identity file: one line per session and model, history on
#           a switch, and no secret or price anywhere.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     Every path is a temp file; nothing touches the operator's state.
# ----------------------------------------------------------------------------
"""Tests for bin/session_identity.py."""

import stat
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))

import session_identity

NOW = datetime(2026, 11, 11, 17, 0, 0)
SENTINEL = "unit-test-secret"


def test_a_first_note_is_written(tmp_path):
    path = tmp_path / "identity.json"
    assert (
        session_identity.note("ses_a", "deepseek", "deepseek-flash", NOW, path) is True
    )
    assert session_identity.read(path)["ses_a"]["model"] == "deepseek-flash"


def test_the_same_model_twice_writes_once(tmp_path):
    path = tmp_path / "identity.json"
    session_identity.note("ses_a", "deepseek", "deepseek-flash", NOW, path)
    before = path.read_text()
    assert (
        session_identity.note("ses_a", "deepseek", "deepseek-flash", NOW, path) is False
    )
    assert path.read_text() == before


def test_a_model_switch_keeps_the_old_one_as_history(tmp_path):
    path = tmp_path / "identity.json"
    session_identity.note("ses_a", "deepseek", "deepseek-flash", NOW, path)
    session_identity.note("ses_a", "deepseek", "deepseek-v4-pro", NOW, path)
    entry = session_identity.read(path)["ses_a"]
    assert entry["model"] == "deepseek-v4-pro"
    assert entry["history"] == [{"provider": "deepseek", "model": "deepseek-flash"}]


def test_the_file_is_owner_only(tmp_path):
    path = tmp_path / "identity.json"
    session_identity.note("ses_a", "deepseek", "deepseek-flash", NOW, path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_no_secret_or_price_reaches_the_file(tmp_path):
    path = tmp_path / "identity.json"
    session_identity.note("ses_a", "deepseek", "deepseek-flash", NOW, path)
    text = path.read_text()
    assert SENTINEL not in text
    assert "cost" not in text and "price" not in text


def test_an_unreadable_file_is_empty(tmp_path):
    path = tmp_path / "identity.json"
    path.write_text("{not json")
    assert session_identity.read(path) == {}


def test_an_empty_field_is_not_recorded(tmp_path):
    path = tmp_path / "identity.json"
    assert session_identity.note("ses_a", "", "deepseek-flash", NOW, path) is False
    assert not path.exists()


def test_provider_and_model_read_back(tmp_path):
    path = tmp_path / "identity.json"
    session_identity.note("ses_a", "deepseek", "deepseek-flash", NOW, path)
    assert session_identity.provider_and_model("ses_a", path) == (
        "deepseek",
        "deepseek-flash",
    )
    assert session_identity.provider_and_model("ses_b", path) == ("", "")
