# ----------------------------------------------------------------------------
#  FILE     test_session_context.py
#  PURPOSE  Prove bin/session_context.py decides first, then assembles.
#  PART OF  retinue
#  CREATED  2026-11-11
# ----------------------------------------------------------------------------
#  READ     Every tree is synthetic under tmp_path, over a real Instance
#           copied from instance.example. No real operator file is read.
# ----------------------------------------------------------------------------
"""Tests for bin/session_context.py."""

import json
import shutil
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "bin"))

import instance
import session_context as sc
from agents_md import GENERATED_MARKER

# --[ 1. builders ]------------------------------------------------------------

PERSONAL_ORDER = ["free", "deepseek", "codex", "copilot", "subscription"]


def build(
    tmp_path: Path,
    *,
    orgs=None,
    org_providers=None,
    operator_context=None,
    operator_context_providers=None,
):
    """A real Instance over a synthetic copy; repo_root is tmp_path/repos."""
    home = tmp_path / "inst"
    shutil.copytree(ENGINE / "instance.example", home)
    data = json.loads((home / "instance.json").read_text())
    data["repo_root"] = str(tmp_path / "repos")
    data["orgs"] = orgs or {}
    if operator_context is not None:
        data["operator_context"] = operator_context
    if operator_context_providers is not None:
        data["operator_context_providers"] = operator_context_providers
    (home / "instance.json").write_text(json.dumps(data))
    roster = json.loads((home / "roster.json").read_text())
    if org_providers is None:
        lists = {org: list(PERSONAL_ORDER) for org in (orgs or {})}
    else:
        lists = org_providers
    roster["org_providers"] = lists
    (home / "roster.json").write_text(json.dumps(roster))
    return instance.load(home)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def repo(tmp_path: Path, org: str, *parts: str) -> Path:
    folder = tmp_path / "repos" / org
    for part in parts:
        folder = folder / part
    folder.mkdir(parents=True, exist_ok=True)
    return folder


ACME = {"acme": {"content_class": "internal"}}

# --[ 2. helpers ]--------------------------------------------------------------


def test_roster_provider_of_inverts_the_id_table():
    assert sc.roster_provider_of("claude-agent") == "subscription"
    assert sc.roster_provider_of("github-copilot") == "copilot"
    assert sc.roster_provider_of("opencode") == "free"
    assert sc.roster_provider_of("deepseek") == "deepseek"


def test_content_class_defaults_to_internal_for_none_and_unknown(tmp_path):
    loaded = build(tmp_path, orgs={"pub": {"content_class": "public"}})
    assert sc.content_class(loaded, "pub") == "public"
    assert sc.content_class(loaded, None) == "internal"
    assert sc.content_class(loaded, "stranger") == "internal"


def test_content_class_without_the_key_is_internal(tmp_path):
    loaded = build(tmp_path, orgs={"acme": {}})
    assert sc.content_class(loaded, "acme") == "internal"


def test_content_class_rejects_other_values_naming_the_org(tmp_path):
    loaded = build(tmp_path, orgs={"acme": {"content_class": "secret"}})
    with pytest.raises(ValueError, match="acme"):
        sc.content_class(loaded, "acme")


def test_operator_files_org_list_beats_the_global_list(tmp_path):
    loaded = build(
        tmp_path,
        orgs={"acme": {"operator_context": ["/o/acme.md"]}, "b": {}},
        org_providers={"acme": PERSONAL_ORDER, "b": PERSONAL_ORDER},
        operator_context=["/o/global.md"],
    )
    assert sc.operator_files(loaded, "acme") == [Path("/o/acme.md")]
    assert sc.operator_files(loaded, "b") == [Path("/o/global.md")]
    assert sc.operator_files(loaded, None) == [Path("/o/global.md")]


def test_operator_files_expands_tilde_and_defaults_to_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    loaded = build(tmp_path, operator_context=["~/me.md"])
    assert sc.operator_files(loaded, None) == [tmp_path / "me.md"]
    assert sc.operator_files(build(tmp_path / "x"), None) == []


# --[ 3. folder chain ]---------------------------------------------------------


def test_chain_runs_outer_to_inner_one_entry_per_directory(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    write(repo(tmp_path, "acme") / "AGENTS.md", "ORG RULES\n")
    write(repo(tmp_path, "acme", "proj") / "AGENTS.md", "PROJ RULES\n")
    cwd = repo(tmp_path, "acme", "proj", "sub")
    decision = sc.decide(loaded, cwd, "claude-agent")
    assert decision.allowed, decision.reason
    text = decision.text
    assert text.index("ORG RULES") < text.index("PROJ RULES")
    assert text.count("## Rules from") == 2


def test_agents_md_is_preferred_over_claude_md_in_one_folder(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    write(folder / "AGENTS.md", "FROM AGENTS\n")
    write(folder / "CLAUDE.md", "FROM CLAUDE\n")
    text = sc.decide(loaded, folder, "claude-agent").text
    assert "FROM AGENTS" in text
    assert "FROM CLAUDE" not in text


def test_claude_md_is_the_fallback(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    write(folder / "CLAUDE.md", "FROM CLAUDE\n")
    assert "FROM CLAUDE" in sc.decide(loaded, folder, "claude-agent").text


def test_folders_without_rules_add_no_entry(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    decision = sc.decide(loaded, folder, "claude-agent")
    assert decision.allowed
    assert "## Rules from" not in decision.text


def test_imports_are_flattened(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    write(folder / "CLAUDE.md", "top\n@extra.md\n")
    write(folder / "extra.md", "IMPORTED BODY\n")
    text = sc.decide(loaded, folder, "claude-agent").text
    assert "IMPORTED BODY" in text
    assert "@extra.md" not in text


def test_worktree_style_cwd_includes_repo_and_worktree_files(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    write(repo(tmp_path, "acme", "proj") / "CLAUDE.md", "REPO RULES\n")
    wt = repo(tmp_path, "acme", "proj", ".wt-x")
    write(wt / "CLAUDE.md", "WORKTREE RULES\n")
    text = sc.decide(loaded, wt, "claude-agent").text
    assert text.index("REPO RULES") < text.index("WORKTREE RULES")


def test_display_paths_collapse_the_home_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme")
    write(folder / "CLAUDE.md", "R\n")
    text = sc.decide(loaded, folder, "claude-agent").text
    assert "## Rules from ~/repos/acme/CLAUDE.md" in text
    assert str(tmp_path) not in text


# --[ 4. operator layer ]-------------------------------------------------------


def operator_tree(tmp_path: Path, **kwargs):
    me = write(tmp_path / "me.md", "OPERATOR PREFS\n")
    loaded = build(tmp_path, operator_context=[str(me)], **kwargs)
    folder = repo(tmp_path, "acme", "proj")
    write(folder / "CLAUDE.md", "PROJ RULES\n")
    return loaded, folder


def test_operator_layer_comes_first(tmp_path):
    loaded, folder = operator_tree(tmp_path, orgs=ACME)
    text = sc.decide(loaded, folder, "claude-agent").text
    assert text.startswith("## Operator context (")
    assert text.index("OPERATOR PREFS") < text.index("PROJ RULES")


def test_operator_layer_stays_on_the_operator_login_by_default(tmp_path):
    # Identity and career are personal: unless the instance says more, a free
    # or metered provider gets the org's rules and not the operator's files.
    loaded, folder = operator_tree(tmp_path, orgs=ACME)
    text = sc.decide(loaded, folder, "deepseek").text
    assert "OPERATOR PREFS" not in text
    assert "PROJ RULES" in text


def test_instance_may_send_the_operator_layer_to_other_providers(tmp_path):
    loaded, folder = operator_tree(
        tmp_path, orgs=ACME, operator_context_providers=["deepseek", "free"]
    )
    for provider_id in ("deepseek", "opencode"):
        assert "OPERATOR PREFS" in sc.decide(loaded, folder, provider_id).text


def test_org_operator_providers_beat_the_instance_list(tmp_path):
    orgs = {
        "acme": {"content_class": "internal", "operator_context_providers": ["free"]}
    }
    loaded, folder = operator_tree(
        tmp_path, orgs=orgs, operator_context_providers=["deepseek"]
    )
    assert "OPERATOR PREFS" in sc.decide(loaded, folder, "opencode").text
    assert "OPERATOR PREFS" not in sc.decide(loaded, folder, "deepseek").text


def test_unknown_operator_provider_refuses_naming_it(tmp_path):
    loaded, folder = operator_tree(
        tmp_path, orgs=ACME, operator_context_providers=["not-a-provider"]
    )
    decision = sc.decide(loaded, folder, "deepseek")
    assert not decision.allowed
    assert "not-a-provider" in decision.reason


def test_per_org_operator_context_beats_the_global_list(tmp_path):
    only = write(tmp_path / "only.md", "ACME ONLY\n")
    orgs = {"acme": {"content_class": "internal", "operator_context": [str(only)]}}
    loaded, folder = operator_tree(tmp_path, orgs=orgs)
    text = sc.decide(loaded, folder, "claude-agent").text
    assert "ACME ONLY" in text
    assert "OPERATOR PREFS" not in text


def test_missing_operator_file_refuses_naming_it(tmp_path):
    loaded = build(tmp_path, orgs=ACME, operator_context=[str(tmp_path / "gone.md")])
    folder = repo(tmp_path, "acme")
    decision = sc.decide(loaded, folder, "claude-agent")
    assert not decision.allowed
    assert "gone.md" in decision.reason
    assert decision.text == ""


# --[ 5. decision ]-------------------------------------------------------------


def test_provider_outside_the_org_list_is_refused_naming_both(tmp_path):
    loaded = build(
        tmp_path,
        orgs=ACME,
        org_providers={"acme": ["subscription", "copilot", "free"]},
        operator_context=[str(tmp_path / "nope.md")],
    )
    folder = repo(tmp_path, "acme")
    (folder / "CLAUDE.md").mkdir()  # would be a file error if it were read
    decision = sc.decide(loaded, folder, "deepseek")
    assert not decision.allowed
    assert "'deepseek'" in decision.reason
    assert "'acme'" in decision.reason
    assert "nope.md" not in decision.reason
    assert "CLAUDE.md" not in decision.reason
    assert decision.text == ""
    assert (decision.org, decision.provider) == ("acme", "deepseek")


def test_copilot_maps_to_github_copilot_and_is_allowed_where_listed(tmp_path):
    orgs = {"acme": {"content_class": "client"}}
    loaded = build(
        tmp_path,
        orgs=orgs,
        org_providers={"acme": ["subscription", "copilot", "free"]},
    )
    decision = sc.decide(loaded, repo(tmp_path, "acme"), "github-copilot")
    assert decision.allowed, decision.reason
    assert decision.provider == "copilot"


def test_copilot_is_refused_where_the_org_does_not_list_it(tmp_path):
    loaded = build(
        tmp_path,
        orgs=ACME,
        org_providers={"acme": ["free", "deepseek", "subscription"]},
    )
    decision = sc.decide(loaded, repo(tmp_path, "acme"), "github-copilot")
    assert not decision.allowed
    assert "'github-copilot'" in decision.reason
    assert "'copilot'" in decision.reason


def test_folder_outside_every_org_uses_the_default_list(tmp_path):
    loaded = build(tmp_path, orgs=ACME, org_providers={"acme": ["subscription"]})
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    for provider_id in ("opencode", "deepseek", "github-copilot", "claude-agent"):
        assert sc.decide(loaded, outside, provider_id).allowed
    assert not sc.decide(loaded, repo(tmp_path, "acme"), "deepseek").allowed


def test_org_without_a_list_is_refused(tmp_path):
    loaded = build(tmp_path, orgs=ACME, org_providers={})
    decision = sc.decide(loaded, repo(tmp_path, "acme"), "claude-agent")
    assert not decision.allowed
    assert "'acme'" in decision.reason
    assert "provider list" in decision.reason


def test_unknown_opencode_id_is_refused_naming_it(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    decision = sc.decide(loaded, repo(tmp_path, "acme"), "gemini")
    assert not decision.allowed
    assert "'gemini'" in decision.reason
    assert "roster provider id" in decision.reason


def test_content_class_decides_nothing(tmp_path):
    orgs = {"acme": {"content_class": "weird"}}
    loaded = build(tmp_path, orgs=orgs)
    assert sc.decide(loaded, repo(tmp_path, "acme"), "claude-agent").allowed
    public = {"acme": {"content_class": "public"}}
    loaded = build(
        tmp_path / "b", orgs=public, org_providers={"acme": ["subscription"]}
    )
    assert not sc.decide(loaded, repo(tmp_path / "b", "acme"), "deepseek").allowed


# --[ 6. failures never leak partial text ]------------------------------------


def test_import_cycle_refuses_with_empty_text(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    write(repo(tmp_path, "acme") / "CLAUDE.md", "OUTER OK\n")
    write(folder / "CLAUDE.md", "@b.md\n")
    write(folder / "b.md", "@CLAUDE.md\n")
    decision = sc.decide(loaded, folder, "claude-agent")
    assert not decision.allowed
    assert "cycle" in decision.reason
    assert decision.text == ""


def test_directory_in_place_of_a_rules_file_refuses_naming_it(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    (folder / "CLAUDE.md").mkdir()
    decision = sc.decide(loaded, folder, "claude-agent")
    assert not decision.allowed
    assert "CLAUDE.md" in decision.reason
    assert decision.text == ""


def test_non_utf8_rules_file_refuses(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme")
    (folder / "CLAUDE.md").write_bytes(b"\xff\xfe\x00bad")
    decision = sc.decide(loaded, folder, "claude-agent")
    assert not decision.allowed
    assert decision.text == ""


# --[ 7. generated AGENTS.md mirrors ]-----------------------------------------


def test_marked_agents_md_yields_to_claude_md_in_the_same_folder(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    write(folder / "AGENTS.md", f"{GENERATED_MARKER}\nSTALE MIRROR\n")
    write(folder / "CLAUDE.md", "LIVE SOURCE\n")
    decision = sc.decide(loaded, folder, "claude-agent")
    assert "LIVE SOURCE" in decision.text
    assert "STALE MIRROR" not in decision.text
    assert "CLAUDE.md" in decision.text


def test_marked_agents_md_without_claude_md_is_used_as_is(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    write(folder / "AGENTS.md", f"{GENERATED_MARKER}\nONLY MIRROR\n")
    assert "ONLY MIRROR" in sc.decide(loaded, folder, "claude-agent").text


def test_unmarked_agents_md_still_wins_over_claude_md(tmp_path):
    loaded = build(tmp_path, orgs=ACME)
    folder = repo(tmp_path, "acme", "proj")
    write(folder / "AGENTS.md", "HAND WRITTEN\n")
    write(folder / "CLAUDE.md", "OTHER\n")
    text = sc.decide(loaded, folder, "claude-agent").text
    assert "HAND WRITTEN" in text
    assert "OTHER" not in text
