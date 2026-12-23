import pytest
import workflow
from workflow import WorkflowError


def test_names_with_key_follow_the_spec():
    names = workflow.plan_names("feat", "retry-sync", "ABC-123")
    assert names == {
        "branch": "feat-ABC-123-retry-sync",
        "change": "abc-123-retry-sync",
    }


def test_names_without_key_have_no_key_part():
    assert workflow.plan_names("fix", "typo") == {
        "branch": "fix-typo",
        "change": "typo",
    }


def test_spike_has_branch_and_no_change():
    assert workflow.plan_names("spike", "probe-cards", "EST-40") == {
        "branch": "spike-EST-40-probe-cards",
        "change": None,
    }


def test_commit_subject_with_and_without_key():
    assert (
        workflow.commit_subject("feat", "retry on timeout", "sync", "ABC-123")
        == "ABC-123 feat(sync): retry on timeout"
    )
    assert (
        workflow.commit_subject("docs", "fix links", "guide")
        == "docs(guide): fix links"
    )


@pytest.mark.parametrize(
    "bad", ["abc-123", "NID123", "ABC-0", "ABC-", "123-ABC", "", None]
)
def test_key_shape_is_refused(bad):
    with pytest.raises(WorkflowError):
        workflow.check_key(bad)


def test_key_prefix_must_be_a_team_of_the_org():
    assert workflow.check_key("EST-1", teams={"EST"}) == "EST-1"
    with pytest.raises(WorkflowError, match="XYZ"):
        workflow.check_key("XYZ-9", teams={"EST"})


@pytest.mark.parametrize("bad", ["Retry", "retry_sync", "retry--sync", "-retry", ""])
def test_slug_is_lowercase_words(bad):
    with pytest.raises(WorkflowError):
        workflow.check_slug(bad)


def test_unknown_type_is_refused():
    with pytest.raises(WorkflowError):
        workflow.branch_name("hotfix", "x", "ABC-1")


def test_no_key_is_not_invented():
    # The engine never fills a key in: without one the names have none.
    assert "ABC" not in workflow.plan_names("feat", "x")["branch"]


def test_validate_workflow_accepts_none_and_a_good_org():
    assert workflow.validate_workflow(None) == []
    good = {
        "stages": {"qa": "QA", "ready": "READY TO RELEASE", "released": "Done"},
        "release_branches": ["stage", "prod"],
        "docs": {"kind": "confluence", "location": "ABC"},
    }
    assert workflow.validate_workflow(good) == []


def test_validate_workflow_names_each_problem():
    bad = {
        "stages": {"shipped": "Done", "qa": ""},
        "release_branches": "prod",
        "docs": {"kind": "wiki"},
    }
    problems = workflow.validate_workflow(bad)
    assert any("shipped" in p for p in problems)
    assert any("workflow.stages.qa" in p for p in problems)
    assert any("release_branches" in p for p in problems)
    assert any("docs.kind" in p for p in problems)


def test_confluence_docs_need_a_space():
    problems = workflow.validate_workflow({"docs": {"kind": "confluence"}})
    assert any("location" in p for p in problems)


def test_repo_docs_need_nothing_more():
    assert workflow.validate_workflow({"docs": {"kind": "repo"}}) == []


def test_release_collects_keys_in_order_and_lists_untagged_commits():
    subjects = [
        "EST-34 chore(retire): drop brief",
        "fix(gate): typo",
        "EST-30 feat(flow): names",
        "EST-30 test: more cases",
        "EST-11 feat(sandbox): boxes",
    ]
    keys, untagged = workflow.parse_release_commits(subjects)
    assert keys == ["EST-34", "EST-30", "EST-11"]
    assert untagged == ["fix(gate): typo"]


def test_release_keys_can_be_limited_to_org_teams():
    keys, _ = workflow.parse_release_commits(
        ["XYZ-9 feat: x", "EST-2 feat: y"], teams={"EST"}
    )
    assert keys == ["EST-2"]


def test_version_must_be_semver_and_higher():
    assert workflow.next_version_ok("v1.4.0", "v1.3.2") == "v1.4.0"
    assert workflow.next_version_ok("v1.4.0", None) == "v1.4.0"
    with pytest.raises(WorkflowError, match="not higher"):
        workflow.next_version_ok("v1.3.0", "v1.3.2")
    with pytest.raises(WorkflowError, match="v1.4.0"):
        workflow.next_version_ok("1.4", "v1.3.2")


def test_stage_selected_without_branch():
    assert workflow.stage_of({"branch": False}) == "selected"


def test_stage_in_progress_while_tasks_are_open():
    assert workflow.stage_of({"branch": True, "open_tasks": 2}) == "in_progress"


def test_stage_qa_when_tasks_are_done_and_not_merged():
    assert (
        workflow.stage_of({"branch": True, "open_tasks": 0, "archived": False}) == "qa"
    )


def test_merged_to_integration_is_ready_not_released():
    facts = {"branch": True, "open_tasks": 0, "merged_integration": True}
    assert workflow.stage_of(facts) == "ready"


def test_merged_to_production_without_tag_is_not_released():
    facts = {"branch": True, "merged_integration": True, "merged_release": True}
    assert workflow.stage_of(facts) == "ready"


def test_released_needs_production_and_a_final_tag():
    facts = {
        "branch": True,
        "merged_integration": True,
        "merged_release": True,
        "final_tag": True,
    }
    assert workflow.stage_of(facts) == "released"


def test_compare_status_reports_mismatch_and_passes_agreement():
    stages = {"qa": "QA", "ready": "READY TO RELEASE"}
    assert workflow.compare_status("qa", stages, "qa") is None
    assert "item says Done" in workflow.compare_status("qa", stages, "Done")
    assert workflow.compare_status("qa", stages, None) is None
    assert "no tracker status" in workflow.compare_status("released", stages, "Done")


def test_release_blocked_without_tag_or_artifact():
    assert workflow.release_problems({"final_tag": True}) == []
    assert "no final" in workflow.release_problems({"final_tag": False})[0]
    problems = workflow.release_problems({"final_tag": True}, artifact_repo=True)
    assert problems and "artifact" in problems[0]
