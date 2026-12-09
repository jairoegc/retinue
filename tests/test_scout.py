# ----------------------------------------------------------------------------
#  FILE     test_scout.py
#  PURPOSE  Prove the scout pipeline: plan, approval, routing, merge, verify,
#           render and the data rules.
#  PART OF  retinue
#  CREATED  2026-12-04
# ----------------------------------------------------------------------------
#  READ     No model and no network: planner answers, scouts and the page
#           fetch are fakes; the run folder is a tmp_path.
# ----------------------------------------------------------------------------

import csv
import io
import json
import random
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import scout

PLAN_TEXT = json.dumps(
    {
        "count": 3,
        "angles": [
            {
                "id": "chile",
                "brief": "robot makers in Chile",
                "not_covered": ["brazil"],
            },
            {
                "id": "brazil",
                "brief": "robot makers in Brazil",
                "not_covered": ["chile"],
            },
            {
                "id": "news",
                "brief": "news about robot launches",
                "not_covered": ["chile", "brazil"],
            },
        ],
    }
)


def make_plan(approved=True, count=3) -> dict:
    plan = scout.parse_plan(PLAN_TEXT, "robot providers in Latin America", 5)
    plan["count"] = count
    plan["approved"] = approved
    return plan


def finding(name="Acme Robotics", url="https://www.acme.cl/x", angle="chile", **over):
    row = {
        "name": name,
        "url": url,
        "claim": "builds warehouse robots",
        "evidence_url": url,
        "angle": angle,
    }
    return row | over


def answer(*rows) -> str:
    return json.dumps(list(rows))


# -- 1. plan -----------------------------------------------------------------


def test_plan_has_disjoint_angles_with_neighbours_named():
    plan = make_plan()
    ids = {a["id"] for a in plan["angles"]}
    assert len(ids) == 3
    for angle in plan["angles"]:
        assert angle["not_covered"] and angle["id"] not in angle["not_covered"]


def test_plan_count_is_within_the_cap():
    plan = scout.parse_plan(PLAN_TEXT, "q", 2)
    assert plan["count"] == 2


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        '{"angles": []}',
        (  # same brief
            '{"angles": [{"id": "a", "brief": "x", "not_covered": ["b"]},'
            ' {"id": "b", "brief": "x", "not_covered": ["a"]}]}'
        ),
        (  # no neighbour named
            '{"angles": [{"id": "a", "brief": "x", "not_covered": []},'
            ' {"id": "b", "brief": "y", "not_covered": ["a"]}]}'
        ),
        '{"angles": [{"id": "a", "brief": "x", "not_covered": ["zz"]}]}',
    ],
)
def test_overlapping_or_broken_plan_is_refused(text):
    with pytest.raises(scout.ScoutError):
        scout.parse_plan(text, "q", 5)


def test_unapproved_plan_runs_no_scout_and_spends_nothing(tmp_path):
    calls = []
    scout.save_plan(tmp_path, make_plan(approved=False))
    with pytest.raises(scout.ScoutError, match="not approved"):
        scout.run_scouts(
            tmp_path,
            scout.load_plan(tmp_path),
            [scout.Slot("local", 2)],
            lambda p, t: calls.append(p) or ("[]", 1.0),
        )
    assert calls == []
    assert scout.read_status(tmp_path) == {}


def test_edits_drop_add_recount_and_withdraw_approval(tmp_path):
    scout.save_plan(tmp_path, make_plan())
    plan = scout.drop_angle(tmp_path, "news")
    assert [a["id"] for a in plan["angles"]] == ["chile", "brazil"]
    assert plan["approved"] is False
    assert plan["count"] == 2  # recounted down to the angles left
    plan = scout.add_angle(tmp_path, "peru", "robot makers in Peru", ["chile"])
    assert "peru" in {a["id"] for a in plan["angles"]}
    assert "peru" in plan["angles"][0]["not_covered"]
    plan = scout.set_count(tmp_path, 1)
    assert plan["count"] == 1
    with pytest.raises(scout.ScoutError):
        scout.set_count(tmp_path, 99)
    with pytest.raises(scout.ScoutError):
        scout.drop_angle(tmp_path, "nope")
    assert "approved: False" in scout.show_plan(scout.load_plan(tmp_path))
    assert scout.approve(tmp_path)["approved"] is True


# -- 2. scouts and routing ---------------------------------------------------


def test_findings_schema_and_empty_result():
    assert scout.parse_findings("[]", "chile") == []
    rows = scout.parse_findings(answer(finding()), "chile")
    assert rows[0]["name"] == "Acme Robotics"
    for bad in ("text", '{"a": 1}', "[1]", answer({"name": "x"})):
        with pytest.raises(scout.FindingsError):
            scout.parse_findings(bad, "chile")


def test_malformed_answer_is_a_failure_and_not_merged(tmp_path):
    plan = make_plan(count=2)
    texts = {"chile": answer(finding()), "brazil": "prose, not findings"}

    def runner(provider, prompt):
        angle = "chile" if "(chile)" in prompt else "brazil"
        return texts[angle], 0.0

    status = scout.run_scouts(tmp_path, plan, [scout.Slot("local", 2)], runner)
    assert status["angles"]["brazil"]["state"] == "failed"
    assert status["angles"]["chile"]["state"] == "done"
    assert {f["angle"] for f in scout.load_findings(tmp_path)} == {"chile"}


def test_cap_of_two_is_never_exceeded_and_overflow_moves_on(tmp_path):
    plan = make_plan(count=3)
    plan["angles"] = [
        {"id": f"a{i}", "brief": f"b{i}", "not_covered": []} for i in range(12)
    ]
    plan["count"] = 12
    lock = threading.Lock()
    now = {"local": 0, "copilot": 0}
    peak = {"local": 0, "copilot": 0}
    used = []

    def runner(provider, prompt):
        with lock:
            now[provider] += 1
            peak[provider] = max(peak[provider], now[provider])
            used.append(provider)
        time.sleep(0.02)
        with lock:
            now[provider] -= 1
        return "[]", 0.0

    slots = [scout.Slot("local", 2), scout.Slot("copilot", 4)]
    status = scout.run_scouts(tmp_path, plan, slots, runner)
    assert peak["local"] <= 2 and peak["copilot"] <= 4
    assert "copilot" in used and "local" in used  # overflow moved on
    assert sum(a["state"] == "done" for a in status["angles"].values()) == 12


def test_throttled_provider_is_skipped_like_an_unavailable_one(tmp_path):
    plan = make_plan(count=2)

    def runner(provider, prompt):
        if provider == "local":
            raise scout.Throttled("rate limit")
        return answer(finding(angle="chile" if "(chile)" in prompt else "brazil")), 0.0

    slots = [scout.Slot("local", 1), scout.Slot("subscription", 1)]
    status = scout.run_scouts(tmp_path, plan, slots, runner)
    assert {a["provider"] for a in status["angles"].values()} == {"subscription"}


def test_scout_cap_stops_and_reports_what_it_has(tmp_path):
    plan = make_plan(count=3)
    status = scout.run_scouts(
        tmp_path,
        plan,
        [scout.Slot("local", 1)],
        lambda p, t: ("[]", 0.0),
        scout.Caps(scouts=1),
    )
    states = [a["state"] for a in status["angles"].values()]
    assert states.count("done") == 1 and states.count("skipped") == 2
    assert "scout cap" in status["stopped"]
    assert "stopped" in scout.status_report(status)


def test_credit_cap_stops_the_run(tmp_path):
    plan = make_plan(count=3)
    status = scout.run_scouts(
        tmp_path,
        plan,
        [scout.Slot("copilot", 1, credits=5)],
        lambda p, t: ("[]", 5.0),
        scout.Caps(credits=5),
    )
    assert status["credits"] == 5.0
    assert "credit cap" in status["stopped"]


def test_done_angles_are_not_run_again_on_resume(tmp_path):
    plan = make_plan(count=2)
    runs = []

    def runner(provider, prompt):
        runs.append(prompt)
        return "[]", 0.0

    scout.run_scouts(tmp_path, plan, [scout.Slot("local", 2)], runner)
    scout.run_scouts(tmp_path, plan, [scout.Slot("local", 2)], runner)
    assert len(runs) == 2


def test_preview_names_the_subscription_spill():
    plan = make_plan()
    plan["angles"] = [
        {"id": f"a{i}", "brief": str(i), "not_covered": []} for i in range(60)
    ]
    plan["count"] = 60
    slots = [
        scout.Slot("local", 2),
        scout.Slot("copilot", 4, credits=1.5),
        scout.Slot("subscription", 1),
    ]
    info = scout.preview(plan, slots, scout.Caps(scouts=100))
    assert sum(info["split"].values()) == 60
    assert info["subscription"] > 0
    assert info["credits"] == pytest.approx(info["split"]["copilot"] * 1.5)
    text = scout.show_preview(info)
    assert "Claude subscription" in text and "estimated credits" in text
    assert scout.preview(plan, slots, scout.Caps(scouts=10))["cut"] == 50


def test_ledger_entry_per_run(tmp_path):
    path = tmp_path / "ledger.jsonl"
    scout.record_ledger(path, scout.ledger_entry("agents", "r1", 7.5, now=lambda: 0))
    entry = json.loads(path.read_text())
    assert entry["task_class"] == "scout" and entry["credits"] == 7.5
    assert entry["org"] == "agents" and entry["month"]


def test_slots_follow_the_org_order_subscription_last_and_approvals():
    roster = {
        "org_providers": {"acme": ["subscription", "copilot", "local"]},
        "providers": {"copilot": {"approvals": {"acme": {"classes": ["internal"]}}}},
    }
    slots = scout.slots_from_roster(roster, "acme", {}, public=True)
    assert [s.name for s in slots] == ["local", "subscription"]  # copilot not public
    with pytest.raises(scout.ScoutError):
        scout.slots_from_roster({"org_providers": {"acme": []}}, "acme", {}, True)


# -- 3. merge, verify, render ------------------------------------------------


def test_two_scouts_on_one_domain_give_one_row_with_count_two():
    rows = scout.merge(
        [
            finding(url="https://www.acme.cl/a", angle="chile"),
            finding(name="ACME Robotics Inc", url="http://acme.cl/b", angle="news"),
            finding(name="Other", url="https://other.br", angle="brazil"),
        ]
    )
    assert len(rows) == 2
    acme = next(r for r in rows if r["name"] == "Acme Robotics")
    assert acme["seen_by"] == 2 and acme["angles"] == ["chile", "news"]


def test_same_name_on_different_domains_still_merges():
    rows = scout.merge(
        [finding(url="https://a.cl"), finding(url="https://b.com", angle="news")]
    )
    assert len(rows) == 1 and rows[0]["seen_by"] == 2


def test_verifier_marks_unsupported_rows_and_keeps_them():
    rows = scout.merge(
        [
            finding(
                name="Real Co", url="https://real.cl", evidence_url="https://real.cl/e"
            ),
            finding(
                name="Ghost Co",
                url="https://ghost.cl",
                evidence_url="https://ghost.cl/e",
            ),
        ]
    )
    pages = {
        "https://real.cl/e": "Real Co builds warehouse robots for retail",
        "https://ghost.cl/e": "A page about gardening",
    }
    out = scout.verify(rows, pages.get, random.Random(1))
    status = {r["name"]: r["status"] for r in out}
    assert len(out) == 2
    assert status == {"Real Co": "verified", "Ghost Co": "unsupported"}


def test_verifier_samples_the_rows_seen_more_than_once():
    rows = scout.merge(
        [
            finding(name=f"N{i}", url=f"https://n{i}.cl", angle=a)
            for i in range(10)
            for a in ("x", "y")
        ]
    )
    fetched = []

    def fetch(url):
        fetched.append(url)

    scout.verify(rows, fetch, random.Random(3))
    assert 0 < len(fetched) < 10
    assert {r["status"] for r in rows} == {"unreachable", "unchecked"}


def test_table_columns_and_sources():
    rows = scout.merge([finding(), finding(angle="news")])
    md = scout.render_markdown(rows).splitlines()
    assert md[0] == "| " + " | ".join(scout.TABLE_COLUMNS) + " |"
    assert "https://www.acme.cl/x" in md[2] and "| 2 |" in md[2]
    parsed = list(csv.reader(io.StringIO(scout.render_csv(rows))))
    assert tuple(parsed[0]) == scout.TABLE_COLUMNS
    assert parsed[1][1] == "https://www.acme.cl/x" and parsed[1][4] == "2"
    book = zipfile.ZipFile(io.BytesIO(scout.render_xlsx(rows)))
    sheet = book.read("xl/worksheets/sheet1.xml").decode()
    assert "Acme Robotics" in sheet and "evidence" in sheet


def test_pdf_goes_to_docs_as_table_and_summary_only():
    rows = scout.verify(scout.merge([finding()]), lambda url: None)
    text = scout.docs_handoff(rows, "q?", {"credits": 0})
    assert "TABLE:" in text and "SUMMARY:" in text
    assert "template" in text.lower()  # asks docs for it; carries none itself
    assert not hasattr(scout, "render_pdf")


# -- 4. data rules -----------------------------------------------------------


def test_scout_prompt_holds_only_question_and_angle():
    angle = {"id": "chile", "brief": "robot makers in Chile", "not_covered": ["brazil"]}
    prompt = scout.scout_prompt("robot providers in Latin America", angle)
    assert "robot providers in Latin America" in prompt
    assert "robot makers in Chile" in prompt and "brazil" in prompt
    assert str(Path.home()) not in prompt


def test_public_question_with_org_content_is_refused():
    with pytest.raises(scout.ScoutError):
        scout.refuse_org_content("find tools like AcmeHub", ["acmehub"])
    scout.refuse_org_content("robot providers", ["acmehub"])


def test_repo_reduction_rejects_name_and_paths():
    paths = ["/home/u/repo/acme/acme-widget-sync"]
    good = scout.reduce_repo(
        lambda prompt: "A service that syncs identity records between systems.",
        "acme-widget-sync",
        paths,
    )
    assert "syncs" in good
    for leaky in (
        "The acme-widget-sync syncs ids.",
        "Lives in /home/u/repo/acme/acme-widget-sync.",
    ):
        with pytest.raises(scout.ScoutError, match="leaks"):
            scout.reduce_repo(lambda p, text=leaky: text, "acme-widget-sync", paths)


def test_reduction_prompt_asks_for_no_names_or_code():
    prompt = scout.reduction_prompt("some-repo")
    assert "No code" in prompt and "secrets" in prompt


def test_json_is_found_after_an_attribution_header_and_fences():
    reply = '[scout@agents | opencode]\n```json\n{"angles": [{"id": "a", "brief": "x", "not_covered": []}]}\n```'
    plan = scout.parse_plan(reply, "q", 3)
    assert plan["angles"][0]["id"] == "a"
    assert scout.parse_findings("[scout@agents]\n[]", "a") == []
    with pytest.raises(scout.ScoutError):
        scout.parse_plan("[scout@agents] sorry, no", "q", 3)


def test_added_angle_with_no_neighbours_sits_beside_all_others(tmp_path):
    scout.save_plan(tmp_path, make_plan())
    plan = scout.add_angle(tmp_path, "peru", "robot makers in Peru", [])
    assert set(plan["angles"][-1]["not_covered"]) == {"chile", "brazil", "news"}
    assert all("peru" in a["not_covered"] for a in plan["angles"][:-1])


def test_verifier_matches_the_core_name_in_visible_text():
    row = {
        "name": "Rever (Chile) - ANYmal reseller",
        "claims": ["official ANYmal reseller in Chile"],
    }
    page = "<script>var x='Rever'</script><p>Rever is the ANYmal reseller in Chile</p>"
    assert scout.core_name(row["name"]) == "Rever"
    assert scout.supports(row, page)
    assert not scout.supports(row, "<script>Rever</script><p>nothing here</p>")


# --[ follow-ups from the first real run ]---------------------------------------


def test_a_fetch_failure_is_unreachable_not_unsupported():
    rows = scout.merge(
        [finding(name="Js Co", url="https://js.cl", evidence_url="https://js.cl/e")]
    )
    out = scout.verify(rows, lambda url: None, random.Random(1))
    assert out[0]["status"] == "unreachable"


def test_one_loading_page_that_does_not_back_the_row_makes_it_unsupported():
    rows = scout.merge(
        [finding(name="Js Co", url="https://js.cl", evidence_url="https://js.cl/e")]
    )
    rows[0]["evidence"] = ["https://js.cl/a", "https://js.cl/b"]
    pages = {"https://js.cl/b": "something unrelated"}
    out = scout.verify(rows, pages.get, random.Random(1))
    assert out[0]["status"] == "unsupported"


def test_status_counts_name_every_status():
    rows = [{"status": "verified"}, {"status": "unreachable"}, {"status": "verified"}]
    assert scout.status_counts(rows) == (
        "2 verified, 0 unsupported, 1 unreachable, 0 unchecked"
    )


def copilot_slots(config):
    roster = {"org_providers": {"agents": ["copilot"]}, "providers": {}}
    return scout.slots_from_roster(roster, "agents", config, True)


def two_angle_plan():
    return {"angles": [{"id": "a"}, {"id": "b"}], "count": 2}


def test_a_copilot_slot_without_credits_warns_in_the_preview():
    slots = copilot_slots({"providers": {"copilot": {"cap": 2}}})
    info = scout.preview(two_angle_plan(), slots, scout.Caps())
    assert info["unpriced"] == ["copilot"]
    assert "providers.copilot.credits" in scout.show_preview(info)


def test_a_copilot_slot_with_credits_does_not_warn():
    slots = copilot_slots({"providers": {"copilot": {"cap": 2, "credits": 1.5}}})
    info = scout.preview(two_angle_plan(), slots, scout.Caps())
    assert info["unpriced"] == [] and info["credits"] == 3.0


def test_an_angle_brief_can_be_edited_and_withdraws_approval(tmp_path):
    scout.save_plan(tmp_path, scout.parse_plan(PLAN_TEXT, "q?", 3))
    scout.approve(tmp_path)
    plan = scout.set_brief(tmp_path, "chile", "robot makers in Chile and Peru")
    assert plan["angles"][0]["brief"] == "robot makers in Chile and Peru"
    assert plan["approved"] is False
    with pytest.raises(scout.ScoutError, match="no angle"):
        scout.set_brief(tmp_path, "nope", "x")


def test_a_scout_answer_that_is_not_findings_is_kept_raw(tmp_path):
    plan = scout.parse_plan(PLAN_TEXT, "q?", 3)
    plan["approved"] = True
    plan["angles"] = plan["angles"][:1]
    plan["count"] = 1
    slots = [scout.Slot("subscription", 1)]
    scout.run_scouts(
        tmp_path, plan, slots, lambda provider, prompt: ("not json at all", 0.0)
    )
    kept = tmp_path / scout.RAW_DIR / "chile.txt"
    assert kept.read_text() == "not json at all"
    note = scout.read_status(tmp_path)["angles"]["chile"]
    assert note["state"] == "failed" and str(kept) in note["note"]


def test_a_long_detailed_claim_is_not_punished_for_its_length():
    # The real case: a page that names the company and shares two of its
    # claim's words was marked unsupported when the test was a share.
    row = {
        "name": "Ruway",
        "claims": [
            "Integrator serving Argentina, Mexico, Colombia, Chile, Peru, "
            + "Uruguay, Paraguay and Brazil with Unitree quadrupeds"
        ],
    }
    page = "<p>Ruway: quadrupeds Unitree para inspeccion en Chile</p>"
    assert scout.supports(row, page)


def test_a_page_that_shares_one_claim_word_is_not_enough():
    row = {"name": "Ruway", "claims": ["Unitree quadruped integrator in Chile"]}
    page = "<p>Ruway - robots de todo tipo para tu empresa</p>"
    assert not scout.supports(row, page)
