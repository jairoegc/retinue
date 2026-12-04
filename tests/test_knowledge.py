# knowledge: the Markdown contract over an org's knowledge roots, pure functions.

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import instance
import knowledge

EXAMPLE = Path(__file__).resolve().parent.parent / "instance.example"
DOC = """# Standards

Intro line.

## Naming

Use snake_case for functions and CamelCase for classes.

## Proposals

Every change starts as a proposal.

### Nested

Nested text is part of Proposals.

## Search

Search folds accents: diseño.
"""


@pytest.fixture
def repo(tmp_path):
    """An instance whose `acme` project is a tree of Markdown under tmp_path."""
    root = tmp_path / "repo"
    docs = root / "acme" / "docs"
    docs.mkdir(parents=True)
    (docs / "standards.md").write_text(DOC, encoding="utf-8")
    (docs / "runbook.md").write_text(
        "# Deploy runbook\n\nRestart the service with systemctl.\n", encoding="utf-8"
    )
    (docs / "deep").mkdir()
    (docs / "deep" / "notes.md").write_text(
        "# Notes\n\nA note about proposals and naming.\n", encoding="utf-8"
    )
    (docs / "image.png").write_bytes(b"\x89PNG")
    loaded = instance.Instance(EXAMPLE)
    loaded.data = json.loads(json.dumps(loaded.data))
    loaded.data["repo_root"] = str(root)
    loaded.data["orgs"] = {"acme": {"knowledge": [str(docs)]}}
    loaded.data["knowledge"] = {"proposals": str(tmp_path / "proposals")}
    loaded.roster = json.loads(json.dumps(loaded.roster))
    loaded.roster["agents"]["planner@acme"]["reads"] = [str(docs)]
    return loaded, docs


def ident(docs: Path, name: str) -> str:
    return str(docs / name)


# --[ 1. roots and ids ]-------------------------------------------------------


def test_a_projects_roots_come_from_the_instance(repo):
    loaded, docs = repo
    assert knowledge.roots(loaded, "acme") == [docs]


def test_a_project_without_roots_is_named_with_the_others(repo):
    loaded, _ = repo
    loaded.data["orgs"]["other"] = {}
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.roots(loaded, "other")
    assert caught.value.code == "unknown_project"
    assert "acme" in caught.value.message


def test_an_onboarding_source_alone_gives_no_knowledge_project(repo):
    loaded, _ = repo
    loaded.data["orgs"]["acme"] = {"onboarding": {"skill": "s", "source": "rules"}}
    assert "acme" not in loaded.knowledge_projects()
    with pytest.raises(knowledge.KnowledgeError, match="no knowledge roots"):
        knowledge.roots(loaded, "acme")


def test_document_ids_are_paths_under_the_repo_root(repo):
    loaded, docs = repo
    assert (
        knowledge.document_id(loaded, docs / "standards.md") == "acme/docs/standards.md"
    )


def test_a_document_outside_the_roots_is_refused(repo, tmp_path):
    loaded, _ = repo
    outside = tmp_path / "elsewhere.md"
    outside.write_text("# x\n")
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.read(loaded, "acme", str(outside))
    assert caught.value.code == "outside_roots"


def test_a_parent_escape_is_refused(repo):
    loaded, docs = repo
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.read(loaded, "acme", str(docs / ".." / ".." / "secret.md"))
    assert caught.value.code == "outside_roots"


def test_a_non_markdown_file_is_refused(repo):
    loaded, docs = repo
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.read(loaded, "acme", ident(docs, "image.png"))
    assert caught.value.code == "not_markdown"


def test_a_missing_document_is_named(repo):
    loaded, docs = repo
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.read(loaded, "acme", ident(docs, "ghost.md"))
    assert caught.value.code == "not_found"


# --[ 2. reading ]-------------------------------------------------------------


def test_reading_a_document_returns_text_title_and_revision(repo):
    loaded, docs = repo
    got = knowledge.read(loaded, "acme", ident(docs, "standards.md"))
    assert got["title"] == "Standards"
    assert got["text"] == DOC
    assert got["revision"] == knowledge.revision(DOC)


def test_the_revision_changes_when_the_bytes_change():
    assert knowledge.revision(DOC) != knowledge.revision(DOC + "\n")


def test_a_section_stops_at_the_next_heading_of_any_level(repo):
    loaded, docs = repo
    got = knowledge.read(
        loaded, "acme", ident(docs, "standards.md"), heading="Proposals"
    )
    assert got["heading"] == "Proposals"
    assert "Every change starts as a proposal." in got["text"]
    assert "Nested text is part of Proposals." in got["text"]
    assert "Search folds accents" not in got["text"]


def test_a_heading_matches_case_and_accents_insensitively(repo):
    loaded, docs = repo
    got = knowledge.read(loaded, "acme", ident(docs, "standards.md"), heading="naming")
    assert got["heading"] == "Naming"


def test_an_unknown_heading_is_refused(repo):
    loaded, docs = repo
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.read(loaded, "acme", ident(docs, "standards.md"), heading="Nothing")
    assert caught.value.code == "no_section"


def test_an_ambiguous_heading_is_refused(repo):
    loaded, docs = repo
    (docs / "twice.md").write_text(
        "# Doc\n\n## Setup\n\none\n\n## Setup again\n\ntwo\n"
    )
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.read(loaded, "acme", ident(docs, "twice.md"), heading="set")
    assert caught.value.code == "ambiguous_section"


def test_an_exact_heading_wins_over_a_partial_one(repo):
    loaded, docs = repo
    (docs / "twice.md").write_text(
        "# Doc\n\n## Setup\n\none\n\n## Setup again\n\ntwo\n"
    )
    got = knowledge.read(loaded, "acme", ident(docs, "twice.md"), heading="Setup")
    assert got["heading"] == "Setup"
    assert "two" not in got["text"]


def test_headings_inside_a_code_fence_are_not_sections(repo):
    loaded, docs = repo
    (docs / "fenced.md").write_text(
        "# Doc\n\n```\n## Not a heading\n```\n\n## Real\n\nbody\n"
    )
    with pytest.raises(knowledge.KnowledgeError):
        knowledge.read(
            loaded, "acme", ident(docs, "fenced.md"), heading="Not a heading"
        )
    got = knowledge.read(loaded, "acme", ident(docs, "fenced.md"), heading="Real")
    assert got["heading"] == "Real"


# --[ 3. searching ]-----------------------------------------------------------


def test_search_ranks_a_title_hit_above_body_hits(repo):
    loaded, _ = repo
    hits = knowledge.search(loaded, "acme", "runbook")
    assert hits[0]["document"].endswith("runbook.md")
    assert hits[0]["snippet"].startswith("# Deploy runbook")


def test_search_reads_subfolders(repo):
    loaded, _ = repo
    assert any(
        hit["document"].endswith("deep/notes.md")
        for hit in knowledge.search(loaded, "acme", "note")
    )


def test_search_folds_accents(repo):
    loaded, _ = repo
    hits = knowledge.search(loaded, "acme", "diseno")
    assert hits and hits[0]["document"].endswith("standards.md")


def test_search_reports_a_revision_per_hit(repo):
    loaded, _ = repo
    hit = knowledge.search(loaded, "acme", "snake_case")[0]
    assert hit["revision"] == knowledge.revision(DOC)


def test_search_honours_the_limit(repo):
    loaded, _ = repo
    assert len(knowledge.search(loaded, "acme", "proposals", limit=1)) == 1


def test_search_with_no_terms_is_refused(repo):
    loaded, _ = repo
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.search(loaded, "acme", "   ")
    assert caught.value.code == "empty_query"


def test_search_skips_a_file_that_is_not_utf8(repo):
    loaded, docs = repo
    (docs / "binary.md").write_bytes(b"\xff\xfe\x00bad")
    assert knowledge.search(loaded, "acme", "snake_case")


# --[ 4. proposing ]-----------------------------------------------------------


def test_a_proposal_is_written_outside_the_document(repo):
    loaded, docs = repo
    got = knowledge.propose(
        loaded,
        "acme",
        ident(docs, "standards.md"),
        knowledge.revision(DOC),
        DOC.replace("snake_case", "snake_case (or kebab-case)"),
        author="planner@acme",
    )
    proposal = Path(got["proposal"])
    assert proposal.is_file()
    assert proposal.parent == Path(loaded.data["knowledge"]["proposals"])
    assert (docs / "standards.md").read_text() == DOC
    assert got["added"] == 1 and got["removed"] == 1


def test_a_proposal_records_who_what_and_which_revision(repo):
    loaded, docs = repo
    got = knowledge.propose(
        loaded,
        "acme",
        ident(docs, "standards.md"),
        knowledge.revision(DOC),
        DOC + "\nMore.\n",
        "planner@acme",
    )
    text = Path(got["proposal"]).read_text()
    assert "project: acme" in text
    assert "acme/docs/standards.md" in text
    assert "author: planner@acme" in text
    assert f"expected revision: {knowledge.revision(DOC)}" in text
    assert "```diff" in text
    assert "## Proposed content" in text
    assert text.endswith("More.\n")


def test_a_stale_revision_is_refused_with_the_live_one(repo):
    loaded, docs = repo
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.propose(
            loaded, "acme", ident(docs, "standards.md"), "sha256:0000", DOC + "\n"
        )
    assert caught.value.code == "stale_revision"
    assert knowledge.revision(DOC) in caught.value.message


def test_an_empty_or_identical_change_is_refused(repo):
    loaded, docs = repo
    rev = knowledge.revision(DOC)
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.propose(loaded, "acme", ident(docs, "standards.md"), rev, "  ")
    assert caught.value.code == "empty_change"
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.propose(loaded, "acme", ident(docs, "standards.md"), rev, DOC)
    assert caught.value.code == "no_change"


def test_two_proposals_in_the_same_second_do_not_collide(repo):
    loaded, docs = repo
    rev = knowledge.revision(DOC)
    first = knowledge.propose(
        loaded, "acme", ident(docs, "standards.md"), rev, DOC + "\none\n"
    )
    second = knowledge.propose(
        loaded, "acme", ident(docs, "standards.md"), rev, DOC + "\ntwo\n"
    )
    assert first["proposal"] != second["proposal"]


def test_a_proposal_folder_inside_a_root_is_refused(repo):
    loaded, docs = repo
    loaded.data["knowledge"]["proposals"] = str(docs / "proposals")
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.propose(
            loaded, "acme", ident(docs, "standards.md"), knowledge.revision(DOC), "x"
        )
    assert caught.value.code == "bad_config"


# --[ 5. who may read ]--------------------------------------------------------


def test_an_agent_reads_its_own_org(repo):
    loaded, _ = repo
    assert knowledge.allowed_projects(loaded, "planner@acme") == ["acme"]


def test_an_agent_with_a_broader_read_grant_sees_another_org(repo):
    loaded, _ = repo
    loaded.data["orgs"]["other"] = {
        "knowledge": [str(Path(loaded.data["repo_root"]) / "acme" / "docs")]
    }
    assert "other" in knowledge.allowed_projects(loaded, "planner@acme")


def test_an_id_the_roster_does_not_know_keeps_its_own_org(repo):
    loaded, _ = repo
    assert knowledge.allowed_projects(loaded, "cv-ocr@acme") == ["acme"]


def test_an_id_whose_org_has_no_knowledge_is_refused(repo):
    loaded, _ = repo
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.allowed_projects(loaded, "ghost@elsewhere")
    assert caught.value.code == "unknown_agent"


def test_the_api_reads_the_agent_from_the_session_folder(repo):
    loaded, docs = repo
    loaded.roster["agents"]["planner@acme"]["home"] = str(docs.parent)
    got = knowledge.handle(
        loaded,
        {
            "action": "search",
            "project": "acme",
            "query": "naming",
            "directory": str(docs / "x"),
        },
    )
    assert got["hits"]


def test_a_foreign_project_is_refused_for_an_agent(repo):
    loaded, docs = repo
    loaded.data["orgs"]["elsewhere"] = {
        "knowledge": [str(docs.parent.parent / "elsewhere")]
    }
    (docs.parent.parent / "elsewhere").mkdir()
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.check_agent(loaded, "planner@acme", "elsewhere")
    assert caught.value.code == "not_allowed"


def test_no_agent_means_the_operator_reading_everything(repo):
    loaded, _ = repo
    knowledge.check_agent(loaded, None, "acme")


# --[ 6. api ]-----------------------------------------------------------------


def test_api_answers_a_search_and_an_error_with_a_code(repo, monkeypatch):
    loaded, _ = repo
    monkeypatch.setattr(knowledge.instance, "current", lambda: loaded)
    answered = json.loads(
        json.dumps(
            knowledge.api('{"action":"search","project":"acme","query":"naming"}')
        )
    )
    assert answered["hits"][0]["document"] == "acme/docs/standards.md"
    refused = knowledge.api(
        '{"action":"read","project":"acme","document":"acme/docs/ghost.md"}'
    )
    assert refused["code"] == "not_found"


def test_api_refuses_a_bad_request_without_crashing(repo, monkeypatch):
    loaded, _ = repo
    monkeypatch.setattr(knowledge.instance, "current", lambda: loaded)
    assert knowledge.api("not json")["code"] == "bad_json"
    assert knowledge.api('{"action":"nope"}')["code"] == "bad_action"
    assert knowledge.api("[]")["code"] == "bad_request"


def test_api_refuses_without_an_instance(monkeypatch):
    monkeypatch.setattr(knowledge.instance, "current", lambda: None)
    assert knowledge.api('{"action":"projects"}')["code"] == "no_instance"


def test_api_lists_the_projects(repo, monkeypatch):
    loaded, docs = repo
    monkeypatch.setattr(knowledge.instance, "current", lambda: loaded)
    got = knowledge.api('{"action":"projects"}')
    assert got["projects"] == [{"project": "acme", "roots": [str(docs)]}]


def test_a_read_finds_its_project_from_the_document_id(repo):
    """Search hands back ids under the repo root; read needs no project then."""
    loaded, _docs = repo
    hit = knowledge.search(loaded, "acme", "runbook", 1)[0]
    assert not hit["document"].startswith("/")
    result = knowledge.handle(loaded, {"action": "read", "document": hit["document"]})
    assert result["project"] == "acme"


def test_a_request_without_any_project_names_the_projects(repo):
    loaded, _docs = repo
    with pytest.raises(knowledge.KnowledgeError) as err:
        knowledge.handle(loaded, {"action": "search", "query": "x"})
    assert err.value.code == "no_project"
    assert "acme" in err.value.message
