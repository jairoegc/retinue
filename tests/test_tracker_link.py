"""bin/tracker_link.py (task-tracker 2.3)."""

import json

import pytest
import tracker_link


def test_the_url_is_the_identity():
    assert tracker_link.attachment_url("acme", "task-7") == "retinue://acme/task-7"
    assert tracker_link.attachment_url("acme", "007") == "retinue://acme/task-7"


def test_linking_twice_gives_the_same_draft():
    first = tracker_link.draft("acme", "task-3", "OPS-12", "Buy a   desk")
    again = tracker_link.draft("acme", "3", "OPS-12", "Buy a desk")
    assert first == again
    assert first["tracker_item"] == "OPS-12"
    assert first["attachment"]["title"] == "Buy a desk"


@pytest.mark.parametrize(
    "args",
    [
        ("Acme", "task-1", "OPS-1", "t"),
        ("acme", "task-x", "OPS-1", "t"),
        ("acme", "task-1", "bad key", "t"),
        ("acme", "task-1", "OPS-1", "   "),
    ],
)
def test_malformed_input_is_refused(args):
    with pytest.raises(tracker_link.LinkError):
        tracker_link.draft(*args)


def test_the_command_prints_json_or_fails_with_a_reason(capsys):
    assert tracker_link.main(["acme", "task-2", "OPS-9", "Fix it"]) == 0
    assert (
        json.loads(capsys.readouterr().out)["attachment"]["url"]
        == "retinue://acme/task-2"
    )
    assert tracker_link.main(["acme", "task-2", "bad key", "Fix it"]) == 1
    assert "tracker_link:" in capsys.readouterr().err
    assert tracker_link.main(["acme"]) == 2
