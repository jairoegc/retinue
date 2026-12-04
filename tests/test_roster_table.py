# ----------------------------------------------------------------------------
#  FILE     test_roster_table.py
#  PURPOSE  Prove the roster table renderer: rows, compact developers, named
#           failures, and that text outside the markers never changes.
#  PART OF  retinue
# ----------------------------------------------------------------------------
#  READ     Every fixture is a temp instance folder with its own roster.json
#           and CLAUDE.md. Roles come from the engine catalog (gate, planner,
#           developer), so no operator file is read.
# ----------------------------------------------------------------------------
"""Tests for bin/roster_table.py."""

import json
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import roster_table
from roster_table import BEGIN, END, RosterTableError

# --[ helpers ]---------------------------------------------------------------


def agent(role: str, description: str | None = "", **extra) -> dict:
    data = {"role": role, "home": "~/nowhere", "org": extra.pop("org", "agents")}
    if description is not None:
        data["description"] = description
    data.update(extra)
    return data


def make_home(tmp: Path, agents: dict, claude_md: str | None = None) -> Path:
    home = tmp / "instance"
    home.mkdir()
    (home / "roster.json").write_text(json.dumps({"agents": agents}))
    if claude_md is not None:
        (home / "CLAUDE.md").write_text(claude_md)
    return home


def marked(body: str = "old table") -> str:
    return f"intro line\n\n{BEGIN}\n{body}\n{END}\n\nfooter line\n"


ROSTER = {
    "gate@agents": agent("gate", "Rules and safety: reviews drafts."),
    "planner@acme": agent("planner", "Acme planning | journeys.", org="acme"),
}


# --[ rows ]------------------------------------------------------------------


def test_an_agent_whose_role_its_repo_carries_renders(tmp_path):
    repo = tmp_path / "sample"
    repo.mkdir()
    (repo / "ROLE.md").write_text("# Sample\n")
    (repo / "agent.json").write_text(
        json.dumps({"schema": 1, "name": "sample", "role_md": "ROLE.md"})
    )
    agents = {
        **ROSTER,
        "sample@agents": {**agent("sample", "Sample work."), "home": str(repo)},
    }
    block = roster_table.render_block(make_home(tmp_path, agents))
    assert "| `sample@agents` | Sample work. |" in block.splitlines()


def test_one_row_per_non_developer_agent_in_roster_order(tmp_path):
    home = make_home(tmp_path, ROSTER)
    block = roster_table.render_block(home)
    lines = block.splitlines()
    assert lines[0] == BEGIN and lines[-1] == END
    assert lines[1:4] == [
        "| Agent | Ask it for |",
        "|---|---|",
        "| `gate@agents` | Rules and safety: reviews drafts. |",
    ]
    assert lines[4] == "| `planner@acme` | Acme planning \\| journeys. |"


def test_description_is_one_line_and_pipes_are_escaped(tmp_path):
    home = make_home(tmp_path, {
        "gate@agents": agent("gate", "first line\nsecond  line | x"),
    })  # fmt: skip
    row = roster_table.render_block(home).splitlines()[3]
    assert row == "| `gate@agents` | first line second line \\| x |"


# --[ developers ]------------------------------------------------------------


def test_developers_get_one_compact_row_per_org(tmp_path):
    agents = dict(ROSTER)
    for name in ("cv-dni", "adv-location", "contract-ts", "contract-py"):
        agents[f"{name}@acme"] = agent("developer", None, org="acme")
    agents["svc@agents"] = agent("developer", "", org="agents")
    home = make_home(tmp_path, agents)

    rows = roster_table.render_block(home).splitlines()
    dev_rows = [r for r in rows if r.startswith("| Developers")]

    assert dev_rows == [
        (
            "| Developers (`acme`) | `cv-dni@acme`, `adv-location@acme`, "
            "`contract-ts@acme`, `contract-py@acme`: repo work through "
            "`devtask.py start` |"
        ),
        (
            "| Developers (`agents`) | `svc@agents`: repo work through "
            "`devtask.py start` |"
        ),
    ]
    assert not any("cv-dni@acme` |" in r for r in rows)


def test_developer_row_sits_where_its_org_first_appears(tmp_path):
    agents = {"dev@acme": agent("developer", None, org="acme")}
    agents.update(ROSTER)
    home = make_home(tmp_path, agents)
    rows = roster_table.render_block(home).splitlines()
    assert rows[3].startswith("| Developers (`acme`)")
    assert rows[4] == "| `gate@agents` | Rules and safety: reviews drafts. |"


# --[ named failures ]--------------------------------------------------------


def test_missing_description_names_the_agent_and_writes_nothing(tmp_path):
    agents = dict(ROSTER)
    agents["gate@agents"] = agent("gate", None)
    text = marked()
    home = make_home(tmp_path, agents, text)

    with pytest.raises(RosterTableError, match="gate@agents has no description"):
        roster_table.render_block(home)
    assert roster_table.main([str(home / "CLAUDE.md"), "--write"]) == 2
    assert (home / "CLAUDE.md").read_text() == text


def test_missing_markers_refuse_to_write(tmp_path, capsys):
    text = "no markers here\n"
    home = make_home(tmp_path, ROSTER, text)

    assert roster_table.main([str(home / "CLAUDE.md"), "--write"]) == 2
    assert "roster:begin" in capsys.readouterr().err
    assert (home / "CLAUDE.md").read_text() == text
    assert roster_table.state(home / "CLAUDE.md") == "missing"


def test_absent_claude_md_is_missing_not_an_error(tmp_path):
    home = make_home(tmp_path, ROSTER)
    assert roster_table.state(home / "CLAUDE.md") == "missing"


def test_reversed_or_repeated_markers_are_refused(tmp_path):
    with pytest.raises(RosterTableError):
        roster_table.splice(f"{END}\n{BEGIN}\n", "x")
    with pytest.raises(RosterTableError):
        roster_table.splice(f"{BEGIN}\n{END}\n{BEGIN}\n{END}\n", "x")


# --[ write, check and outside text ]-----------------------------------------


def test_write_replaces_only_the_block(tmp_path):
    home = make_home(tmp_path, ROSTER, marked())
    claude_md = home / "CLAUDE.md"

    assert roster_table.main([str(claude_md), "--write"]) == 0

    text = claude_md.read_text()
    assert text.startswith("intro line\n\n" + BEGIN + "\n")
    assert text.endswith("\n" + END + "\n\nfooter line\n")
    assert "| `gate@agents` |" in text


def test_text_outside_the_markers_is_left_untouched(tmp_path):
    outside = "# Title\n\n| hand | table |\n\n## Instance specifics\n- keep me\n"
    claude_md_text = f"{outside}{BEGIN}\nold\n{END}\n{outside}"
    home = make_home(tmp_path, ROSTER, claude_md_text)

    roster_table.main([str(home / "CLAUDE.md"), "--write"])

    text = (home / "CLAUDE.md").read_text()
    head, _, rest = text.partition(BEGIN)
    tail = rest.partition(END)[2]
    assert head == outside and tail == "\n" + outside


def test_check_is_current_after_write_and_stale_after_a_roster_change(tmp_path, capsys):
    home = make_home(tmp_path, ROSTER, marked())
    claude_md = home / "CLAUDE.md"
    roster_table.main([str(claude_md), "--write"])
    before = claude_md.read_text()

    assert roster_table.main([str(claude_md), "--check"]) == 0
    assert roster_table.state(claude_md) == "current"
    assert claude_md.read_text() == before

    agents = dict(ROSTER)
    agents["new@agents"] = agent("gate", "A new reviewer.")
    (home / "roster.json").write_text(json.dumps({"agents": agents}))

    assert roster_table.state(claude_md) == "stale"
    assert roster_table.main([str(claude_md), "--check"]) == 1
    assert "stale" in capsys.readouterr().out
    assert claude_md.read_text() == before  # --check never writes


def test_print_mode_writes_nothing(tmp_path, capsys):
    home = make_home(tmp_path, ROSTER, marked())
    assert roster_table.main([str(home / "CLAUDE.md")]) == 0
    assert capsys.readouterr().out.startswith(BEGIN)
    assert (home / "CLAUDE.md").read_text() == marked()
