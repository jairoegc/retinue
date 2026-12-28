# ----------------------------------------------------------------------------
#  FILE     test_doctor_repo_config.py
#  PURPOSE  The doctor names local MCP servers a repo's config would run.
#  PART OF  retinue
# ----------------------------------------------------------------------------
import json
import shutil
from pathlib import Path

import doctor
from doctor_checks import repo_config

ENGINE = Path(__file__).resolve().parent.parent


def test_only_unnamed_enabled_local_servers_are_reported(tmp_path):
    home = tmp_path / "inst"
    shutil.copytree(ENGINE / "instance.example", home)
    data = json.loads((home / "instance.json").read_text())
    data["repo_root"] = str(tmp_path / "repos")
    data["orgs"].setdefault("acme", {})
    data["local_mcp"] = {"mine": {"by": "operator", "on": "2026-01-01"}}
    (home / "instance.json").write_text(json.dumps(data))
    repo = tmp_path / "repos/acme/app"
    repo.mkdir(parents=True)
    local = {"type": "local", "command": ["x"]}
    servers = {"mine": local, "theirs": local, "off": {**local, "enabled": False}}
    servers["far"] = {"type": "remote", "url": "https://example.org"}
    (repo / "opencode.json").write_text(json.dumps({"mcp": {"servers": servers}}))

    results = repo_config.check_repo_config(doctor.make_context(home))

    text = "\n".join(r.evidence for r in results)
    assert "theirs" in text
    assert "mine" not in text and "off" not in text and "far" not in text
