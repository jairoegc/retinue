# ----------------------------------------------------------------------------
#  FILE     test_session_context_script.py
#  PURPOSE  Prove hooks/session_context.py: JSON in, verdict out, fail closed.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     Runs the script as a real subprocess with HOME at a temp dir,
#           like persona's tests. Folders are synthetic under tmp_path.
# ----------------------------------------------------------------------------

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from gate_helpers import DELEGATED_ENV, ENGINE_HOOKS_DIR

SUBSCRIPTION_MODEL = {"providerID": "claude-agent", "id": "sonnet"}
COPILOT_MODEL = {"providerID": "github-copilot", "id": "gpt-4.1"}
REFUSED_MODEL = {"providerID": "deepseek", "id": "chat"}

# --[ 1. helpers ]-------------------------------------------------------------


def run_script(
    home: Path, stdin: str, script: Path = ENGINE_HOOKS_DIR / "session_context.py"
) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != DELEGATED_ENV}
    env["HOME"] = str(home)
    return subprocess.run(
        [sys.executable, str(script)],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def ask(home: Path, cwd: Path, model: dict | None) -> subprocess.CompletedProcess:
    event = {"cwd": str(cwd)}
    if model is not None:
        event["model"] = model
    return run_script(home, json.dumps(event))


def verdict(done: subprocess.CompletedProcess) -> dict:
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture
def org_folder(home: Path, instance_dir: Path) -> Path:
    # An org folder under the default repo root (HOME/repo) with one rules file
    # and a corporate provider list: Copilot yes, DeepSeek no.
    data = json.loads((instance_dir / "instance.json").read_text())
    data["orgs"] = {"acme": {"content_class": "internal"}}
    (instance_dir / "instance.json").write_text(json.dumps(data))
    roster = json.loads((instance_dir / "roster.json").read_text())
    roster["org_providers"] = {"acme": ["subscription", "copilot", "free"]}
    (instance_dir / "roster.json").write_text(json.dumps(roster))
    folder = home / "repo/acme/proj"
    folder.mkdir(parents=True)
    (folder / "AGENTS.md").write_text("ACME RULES\n")
    return folder


# --[ 2. verdicts ]------------------------------------------------------------


def test_allowed_session_returns_the_rules_text(home, org_folder):
    out = verdict(ask(home, org_folder, SUBSCRIPTION_MODEL))
    assert out["allowed"] is True
    assert out["reason"] == ""
    assert "ACME RULES" in out["text"]


def test_copilot_is_allowed_where_the_org_lists_it(home, org_folder):
    out = verdict(ask(home, org_folder, COPILOT_MODEL))
    assert out["allowed"] is True
    assert out["reason"] == ""
    assert "ACME RULES" in out["text"]


def test_provider_outside_the_org_list_is_refused_with_a_reason_and_no_text(
    home, org_folder
):
    done = ask(home, org_folder, REFUSED_MODEL)
    out = verdict(done)
    assert out["allowed"] is False
    assert "deepseek" in out["reason"]
    assert "acme" in out["reason"]
    assert out["text"] == ""
    assert "ACME RULES" not in done.stderr


def test_no_instance_is_allowed_with_empty_text(tmp_path):
    # No pointer at all: there is nothing to enforce here. The tool guards
    # still fail closed on their own.
    bare_home = tmp_path / "bare"
    bare_home.mkdir()
    out = verdict(ask(bare_home, bare_home, REFUSED_MODEL))
    assert out == {"allowed": True, "reason": "", "text": ""}


# --[ 3. fail closed ]---------------------------------------------------------


def test_garbage_stdin_is_refused(home, org_folder):
    out = verdict(run_script(home, "not json {"))
    assert out["allowed"] is False
    assert out["reason"]
    assert out["text"] == ""


def test_missing_model_is_refused(home, org_folder):
    out = verdict(ask(home, org_folder, None))
    assert out["allowed"] is False
    assert "model" in out["reason"]


def test_missing_cwd_is_refused(home, org_folder):
    out = verdict(run_script(home, json.dumps({"model": SUBSCRIPTION_MODEL})))
    assert out["allowed"] is False


def test_unreadable_instance_is_refused(home, instance_dir, org_folder):
    (instance_dir / "roster.json").write_text("{broken")
    out = verdict(ask(home, org_folder, SUBSCRIPTION_MODEL))
    assert out["allowed"] is False
    assert out["text"] == ""
