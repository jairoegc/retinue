import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from gate_helpers import DELEGATED_ENV, ENGINE_HOOKS_DIR

CARD = """# {name}
Epithet of the {role}.

## Lore
{name} does the {role}'s work.

## Voice
Plain.

## Greets
"Hello."

## Refuses
"No."

## Reports
Conclusion first.

## Sigil
glyph: *
colour: #000000
"""


@pytest.fixture
def cast_dir(home: Path, instance_dir: Path) -> Path:
    # Adds a cast, roles and a developer repo to the neutral gate instance.
    folder = home / "casts/office"
    folder.mkdir(parents=True)
    for role, name in (("orchestrator", "Chief"), ("gate", "Warden")):
        (folder / f"{role}.md").write_text(CARD.format(name=name, role=role))
    data = json.loads((instance_dir / "instance.json").read_text())
    data["cast"] = str(folder)
    (instance_dir / "instance.json").write_text(json.dumps(data))
    roster = json.loads((instance_dir / "roster.json").read_text())
    agents = roster["agents"]
    agents["chief@personal"]["role"] = "orchestrator"
    agents["warden@personal"]["role"] = "gate"
    agents["planner@acme"]["role"] = "planner"
    agents["homeless@personal"] = {"role": "gate"}
    agents["app@acme"] = {"role": "developer", "home": str(home / "repo/acme/app")}
    # A home nested inside another agent's home.
    agents["inner@personal"] = {
        "role": "gate", "home": str(instance_dir / "sub"), "persona": "Inner",
    }  # fmt: skip
    (instance_dir / "roster.json").write_text(json.dumps(roster))
    return folder


def start(
    home: Path, cwd: Path, script: Path = ENGINE_HOOKS_DIR / "persona.py"
) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != DELEGATED_ENV}
    env["HOME"] = str(home)
    event = {"hook_event_name": "SessionStart", "source": "startup", "cwd": str(cwd)}
    return subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def context(done: subprocess.CompletedProcess) -> str | None:
    assert done.returncode == 0, done.stderr
    if not done.stdout.strip():
        return None
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    return out["additionalContext"]


def test_agent_session_gets_its_card_and_the_dialogue_rules(home, cast_dir):
    text = context(start(home, home / "repo/agents/warden"))
    assert text.startswith("# Warden")
    assert "Script style" in text
    assert "colour" not in text


def test_session_in_a_subfolder_of_a_home_gets_that_agent(home, cast_dir):
    text = context(start(home, home / "repo/agents/warden/docs/deep"))
    assert text.startswith("# Warden")


def test_nested_homes_pick_the_inner_agent(home, cast_dir, instance_dir):
    text = context(start(home, instance_dir / "sub"))
    assert text.startswith("# Inner")


def test_developer_repo_gets_nothing(home, cast_dir):
    assert context(start(home, home / "repo/acme/app")) is None


def test_unlisted_folder_gets_nothing(home, cast_dir):
    assert context(start(home, home / "elsewhere")) is None


def test_no_cast_gets_nothing(home, instance_dir):
    assert context(start(home, home / "repo/agents/warden")) is None


def test_no_instance_gets_nothing(home):
    (home / ".config/retinue/instance").unlink()
    assert context(start(home, home / "repo/agents/warden")) is None


def test_missing_card_starts_quietly_with_one_stderr_line(home, cast_dir):
    # planner has no card in this cast.
    done = start(home, home / "repo/acme/planning")
    assert context(done) is None
    assert len(done.stderr.strip().splitlines()) == 1
    assert "planner" in done.stderr


def test_corrupt_instance_starts_quietly(home, cast_dir, instance_dir):
    (instance_dir / "instance.json").write_text("{not json")
    done = start(home, home / "repo/agents/warden")
    assert context(done) is None
    assert done.stderr.strip()


def test_agent_without_a_home_never_matches(home, cast_dir):
    # The hook inherits this process's cwd; Path("") would resolve to it.
    assert context(start(home, Path.cwd())) is None
