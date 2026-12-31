# Doctor area `memory` (agent-memory 3.5).

import json
import os
import stat
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import memory_notes
from doctor_checks import memory
from doctor_checks.core import AMBER, GREEN, RED
from memory_world import build


def binary(opt: Path, cloud="Cloud status: not configured (no effective server URL)"):
    path = opt / "3.7.2/engram"
    path.parent.mkdir(parents=True)
    path.write_text(
        f'#!/bin/sh\nif [ "$1" = version ]; then echo "engram 3.7.2"; else echo "{cloud}"; fi\n'
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def stores(state: Path, *orgs):
    for org in orgs:
        (state / "memory" / org).mkdir(parents=True)


def levels(results):
    return {r.status for r in results}


def test_not_declared_reports_nothing(tmp_path):
    assert memory.check_stores({}, tmp_path / "s", tmp_path / "o") == []


def test_declared_and_healthy_is_green(tmp_path):
    binary(tmp_path / "opt")
    stores(tmp_path / "s", "agents")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert levels(out) == {GREEN}


def test_missing_binary_is_red(tmp_path):
    stores(tmp_path / "s", "agents")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert RED in levels(out)


def test_cloud_configured_is_red(tmp_path):
    binary(tmp_path / "opt", cloud="Cloud status: enabled, server https://x")
    stores(tmp_path / "s", "agents")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert RED in levels(out)


def test_unwritable_store_is_red(tmp_path):
    binary(tmp_path / "opt")
    stores(tmp_path / "s", "agents")
    os.chmod(tmp_path / "s/memory/agents", 0o500)
    try:
        out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    finally:
        os.chmod(tmp_path / "s/memory/agents", 0o700)
    if os.geteuid() != 0:
        assert RED in levels(out)


NOW = 1_800_000_000.0
DAY = 86_400


def capture_results(tmp_path, status):
    loaded = build(tmp_path)
    if status is not None:
        path = memory_notes.state_paths.state_root(loaded.home) / "memory/capture.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(status))
    try:
        return memory.check_capture(loaded, loaded.home, NOW)
    finally:
        if status is not None:
            path.unlink()


def test_capture_is_not_checked_with_memory_off(tmp_path):
    loaded = build(tmp_path, orgs=[])
    assert memory.check_capture(loaded, loaded.home, NOW) == []


@pytest.mark.parametrize(
    "status,word",
    [
        (None, "has not run"),
        ({"last_run": NOW - 3 * DAY, "model_ok": NOW}, "last ran 3 days ago"),
        ({"last_run": NOW, "first_run": NOW - 8 * DAY}, "local model"),
        ({"last_run": NOW, "model_ok": NOW - 8 * DAY}, "local model"),
    ],
)
def test_a_stopped_capture_or_model_is_amber(tmp_path, status, word):
    [result] = [r for r in capture_results(tmp_path, status) if r.status == AMBER]
    assert word in result.evidence
    if "model" not in word:
        assert "-memory.timer" in result.evidence


def test_a_fresh_capture_shows_the_counts_per_agent(tmp_path):
    loaded = build(tmp_path)
    db = memory_notes.open_db(memory_notes.store_dir(loaded, "acme"))
    for number, status in enumerate(("candidate", "confirmed", "confirmed")):
        note = memory_notes.add(
            db, "planner@acme", "planner", "decision", f"rule {number}", "",
            "2026-12-01", "ses_a",
        )  # fmt: skip
        memory_notes.set_status(db, note, status)
    db.commit()
    db.close()
    out = memory.check_capture(loaded, loaded.home, NOW)
    path = memory_notes.store_dir(loaded, "acme") / memory_notes.DB_NAME
    path.unlink()
    [counts] = [r for r in out if r.agent == "planner@acme"]
    assert counts.status == GREEN
    assert "1 candidate, 2 confirmed, 0 archived" in counts.evidence


def test_a_notes_file_that_cannot_be_written_is_red(tmp_path):
    loaded = build(tmp_path)
    store = memory_notes.store_dir(loaded, "acme")
    store.mkdir(parents=True, exist_ok=True)
    (store / memory_notes.DB_NAME).write_text("broken")
    out = memory.check_capture(loaded, loaded.home, NOW)
    (store / memory_notes.DB_NAME).unlink()
    assert RED in levels(out)


def test_declared_without_stores_is_amber(tmp_path):
    binary(tmp_path / "opt")
    out = memory.check_stores({"engram": {}}, tmp_path / "s", tmp_path / "opt")
    assert AMBER in levels(out)
