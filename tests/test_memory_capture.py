# bin/memory_capture.py: notes read from sessions, then reviewed.

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import memory_capture as mc
import memory_notes as mn
from memory_world import (
    DAY_MS,
    FIRST_MS,
    assistant,
    build,
    fake_engram,
    session,
    summary,
    user,
)

NOW = FIRST_MS / 1000 + 30 * DAY_MS / 1000
RULE = "Releases are cut from the staging branch only."
REWORDED = "Only the staging branch is used to cut releases."


class World:
    def __init__(self, tmp_path, orgs=("acme",)):
        self.loaded = build(tmp_path, orgs=orgs)
        self.binary = fake_engram(tmp_path)
        self.db_file = tmp_path / "accounts/front-retinue/data/opencode/oc.db"
        self.planner = tmp_path / "repos/acme/planner"
        self.other = tmp_path / "repos/globex/a"
        self.asked = []
        self.answer = lambda a, b: "different"
        self.up = True

    def session(self, sid, *messages, **kwargs):
        folder = kwargs.pop("folder", self.planner)
        session(self.db_file, sid, folder, *messages, **kwargs)

    def ask(self, prompt):
        self.asked.append(prompt)
        a = prompt.split("\nA: ")[1].split("\n")[0]
        b = prompt.split("\nB: ")[1].split("\n")[0]
        return self.answer(a, b)

    def run(self, now=NOW):
        return mc.run(
            self.loaded,
            databases=[self.db_file],
            binary=self.binary,
            ask=self.ask if self.up else None,
            now=now,
        )

    def notes(self, org="acme"):
        path = mn.store_dir(self.loaded, org) / mn.DB_NAME
        if not path.exists():
            return []
        db = mn.open_db(mn.store_dir(self.loaded, org))
        rows = [dict(r) for r in db.execute("SELECT * FROM notes ORDER BY id")]
        db.close()
        return rows


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_a_session_that_compacted_gives_candidates(world):
    world.session("ses_a", user("go"), summary(RULE))
    world.run()
    [note] = world.notes()
    assert note["text"] == RULE and note["status"] == "candidate"
    assert note["agent"] == "planner@acme" and note["date"] == "2026-12-01"
    assert note["session"] == "ses_a" and note["kind"] == "decision"


def test_an_org_that_is_off_gives_nothing(world):
    world.session("ses_a", user("go"), summary(RULE), folder=world.other)
    world.run()
    assert world.notes("globex") == [] and world.notes() == []


def test_nothing_is_read_with_memory_off(tmp_path):
    world = World(tmp_path, orgs=())
    world.session("ses_a", user("go"), summary(RULE))
    assert world.run()["sessions"] == 0


def test_a_tool_output_or_a_plain_document_is_not_a_summary(world):
    document = f"## Decisions\n- {RULE}\n"
    world.session(
        "ses_a",
        user("go"),
        assistant(document, tool=f"## Objective\n\n{document}"),
    )
    world.run()
    assert world.notes() == []


def test_key_learnings_are_taken(world):
    world.session(
        "ses_a",
        user("go"),
        assistant(f"Done.\n\n## Key Learnings:\n\n1. {RULE}\n\n## Next\n- not this"),
    )
    world.run()
    assert [(n["kind"], n["text"]) for n in world.notes()] == [("learning", RULE)]


def test_a_correction_keeps_the_line_and_what_it_answers(world):
    world.session(
        "ses_a",
        user("don't count the very first message of a session"),
        assistant("I read the file. I will release from the dev branch."),
        user("No, always release from the staging branch.\nthanks"),
    )
    world.run()
    [note] = world.notes()
    assert note["kind"] == "correction"
    assert note["text"] == "No, always release from the staging branch."
    assert note["context"] == "I will release from the dev branch."


@pytest.mark.parametrize(
    "text",
    [
        "[Agent message m-1 from x] never push to the release branch",
        "<background-result>never push to the release branch</background-result>",
        "```\nnever push to the release branch\n```",
        "<pasted_content id=1>\nnever push to the release branch\n</pasted_content id=1>",
        "can you look at why the release never finishes?",
    ],
)
def test_agent_pasted_or_ordinary_text_is_not_a_correction(world, text):
    world.session("ses_a", user("go"), assistant("Ok."), user(text))
    world.run()
    assert world.notes() == []


@pytest.mark.parametrize(
    "text",
    [
        "aunque los approve id ya no los usamos, usamos las cards",
        "vamos no eximiremos grant",
        "we don't promote to the release branch yet",
    ],
)
def test_a_correction_said_mid_line_is_kept(world, text):
    world.session("ses_a", user("go"), assistant("Ok."), user(text))
    world.run()
    assert [n["text"] for n in world.notes()] == [text]


def test_a_subagent_or_delegated_session_has_no_operator(world):
    line = user("Never push to the release branch.")
    world.session("ses_a", user("go"), assistant("Ok."), line, parent="ses_p")
    world.session("ses_d", user("go"), assistant("Ok."), line)
    log = mc.state_paths.state_root(world.loaded.home) / "delegations"
    log.mkdir(parents=True, exist_ok=True)
    (log / "2026-12.jsonl").write_text(json.dumps({"session_id": "ses_d"}) + "\n")
    try:
        world.run()
    finally:
        (log / "2026-12.jsonl").unlink()
    assert world.notes() == []


def test_a_subagents_task_instructions_are_not_notes(world):
    world.session("ses_child", user("go"), summary(RULE), parent="ses_p")
    world.run()
    assert world.notes() == []


def test_a_secret_is_never_stored(world):
    key = "sk-" + "a1B2c3D4" * 5
    world.session("ses_a", user("go"), summary(f"The deploy key is {key} for now."))
    world.run()
    assert world.notes() == []


def test_seven_summaries_of_one_session_stay_one_candidate(world):
    world.session("ses_a", user("go"), *[summary(RULE)] * 7)
    world.session("ses_child", summary(RULE), parent="ses_a")
    world.session("ses_fork", summary(RULE), fork="ses_a")
    world.run()
    [note] = world.notes()
    assert note["status"] == "candidate"


def test_a_second_session_repeats_without_the_model(world):
    world.session("ses_a", user("go"), summary(RULE))
    world.session("ses_b", user("go"), summary(RULE), day=1)
    world.run()
    assert [n["status"] for n in world.notes()] == ["candidate"]
    assert world.asked == []


def test_past_sessions_are_taken_oldest_first(world):
    world.session("ses_new", user("go"), summary(RULE), day=5)
    world.session("ses_old", user("go"), summary(RULE), day=1)
    world.run()
    [note] = world.notes()
    assert note["session"] == "ses_old" and note["date"] == "2026-12-02"


def test_a_session_is_read_again_only_once_it_grew(world):
    world.session("ses_a", user("go"), summary(RULE))
    assert world.run()["sessions"] == 1
    assert world.run()["sessions"] == 0
    world.session("ses_a", user("go"), summary(RULE), summary(RULE + " Always."))
    assert world.run()["sessions"] == 1
    assert len(world.notes()) == 2


def test_a_session_still_in_use_waits(world):
    world.session("ses_a", user("go"), summary(RULE))
    assert world.run(now=FIRST_MS / 1000 + 5)["sessions"] == 0


def test_same_under_both_prompts_joins(world):
    world.session("ses_a", user("go"), summary(RULE))
    world.session("ses_b", user("go"), summary(REWORDED), day=1)
    world.answer = lambda a, b: "same"
    world.run()
    first, second = world.notes()
    assert first["status"] == "candidate"
    assert (second["status"], second["merged_into"]) == ("joined", first["id"])
    assert len(world.asked) == 2 and world.asked[0] != world.asked[1]
    # B is the newer note.
    assert f"A: {RULE}\nB: {REWORDED}" in world.asked[0]


@pytest.mark.parametrize("answers", [("same", "different"), ("contradicts",) * 2])
def test_anything_else_keeps_both(world, answers):
    said = iter(answers)
    world.session("ses_a", user("go"), summary(RULE))
    world.session("ses_b", user("go"), summary(REWORDED), day=1)
    world.answer = lambda a, b: next(said)
    world.run()
    assert [(n["status"], n["reviewed"]) for n in world.notes()] == [
        ("candidate", 1),
        ("candidate", 1),
    ]


def test_without_the_model_a_note_waits_and_is_compared_later(world):
    world.up = False
    world.session("ses_a", user("go"), summary(RULE))
    world.session("ses_b", user("go"), summary(REWORDED), day=1)
    world.run()
    assert [n["reviewed"] for n in world.notes()] == [0, 0]
    world.up = True
    world.answer = lambda a, b: "same"
    world.run()
    assert [n["status"] for n in world.notes()] == ["candidate", "joined"]


def test_a_model_that_fails_midway_leaves_the_rest_waiting(world):
    world.session("ses_a", user("go"), summary(RULE, REWORDED))

    def broken(a, b):
        raise OSError("down")

    world.answer = broken
    world.run()
    assert [n["reviewed"] for n in world.notes()] == [1, 0]
    assert "model_ok" not in mc.read_status(world.loaded)


def test_an_old_copy_of_the_messages_is_not_read_twice(world):
    world.session("ses_a", user("Never push to the release branch."), assistant("Ok."))
    db = sqlite3.connect(world.db_file)
    db.execute("CREATE TABLE session_entry AS SELECT * FROM session_message")
    db.commit()
    db.close()
    world.run()
    assert world.notes() == []


def test_the_notes_reach_engram_labelled(world, tmp_path):
    world.session("ses_a", user("go"), summary(RULE))
    world.run()
    store = mn.store_dir(world.loaded, "acme")
    [entry] = json.loads((store / "engram.json").read_text()).values()
    assert "candidate memory" in entry["content"] and RULE in entry["content"]


def test_the_run_is_recorded_for_the_doctor(world):
    world.up = False
    world.run()
    status = mc.read_status(world.loaded)
    assert status["last_run"] == NOW and status["first_run"] == NOW
    assert "model_ok" not in status
    world.up = True
    world.run(now=NOW + 60)
    status = mc.read_status(world.loaded)
    assert status["model_ok"] == NOW + 60 and status["first_run"] == NOW


@pytest.mark.parametrize(
    "reply,word",
    [("Different.", "different"), ("not same, so different", "different"), ("", "")],
)
def test_the_models_answer_is_one_word(reply, word):
    assert mc.verdict(reply) == word


def test_the_units_run_the_installed_engine(world, tmp_path):
    ran = []
    mc.install(world.loaded, tmp_path / "units", lambda argv, **kw: ran.append(argv))
    prefix = world.loaded.unit_prefix()
    service = (tmp_path / "units" / f"{prefix}-memory.service").read_text()
    assert "memory_capture.py run" in service and "Nice=19" in service
    assert (tmp_path / "units" / f"{prefix}-memory.timer").exists()
    assert ran[-1][-1] == f"{prefix}-memory.timer"
