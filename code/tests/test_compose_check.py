"""Offline checks of the model Composer's Python side ($0, no model calls).

Run:  python code/tests/test_compose_check.py

Feeds made-up model answers (Composition objects) through skills/compose_plan
check() on sample cases and asserts what is kept, dropped and added:
  * schema strict (every field required, no extra keys)
  * test cost fields equal the worked samples: case_636 50 / 60 / true,
    case_637 50 / 30 / false (prices from the answer key's Intent)
  * an unbacked number sends the rationale back to the template's
  * an unknown ad, a segment of another ad, a copy line not in the copy are dropped
  * a video reference is written by Python from the segment (case_01: 00:03–00:04)
  * an unknown comparison, an unknown source ID are dropped
  * a result deadline adds fits_deadline: null
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from core.trace import CaseTrace  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402
from skills.compose_plan import skill as cm  # noqa: E402
from skills.compose_plan import template  # noqa: E402
from skills.compose_plan import derived as derive  # noqa: E402
from skills.compose_plan.schema import Composition, CreativeRec, Finding, NewCreative, ProposedTest, Ref  # noqa: E402
from skills.evidence import skill as evidence  # noqa: E402
from skills.metrics_allocation import skill as ma  # noqa: E402
from skills.parse_request.schema import Condition, Intent, ResultDeadline, TestPricing  # noqa: E402

store = DataStore()
REQS = {r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "sample_marketing_requests.csv")}
GOLD = json.loads((CODE_DIR / "tests" / "gold_intents.json").read_text(encoding="utf-8"))["cases"]


def intent_for(cid: str, **over) -> Intent:
    g = GOLD[cid]
    tp = g["test_pricing"]
    base = dict(summary="", markets_to_book=[], closures=[], min_confirmed_outcomes=g["min_confirmed_outcomes"],
                test_pricing=None if tp is None else TestPricing(quote="q", arms=None, **tp),
                result_deadline=None, conditions=[], asks=[], missing_evidence=[])
    base.update(over)
    return Intent(**base)


def setup(cid: str, intent: Intent | None):
    tr = CaseTrace(cid)
    pack = evidence.run(REQS[cid], store, tr)
    m = ma.compute_metrics(pack, tr, intent)
    a = ma.allocate(pack, m, tr, intent)
    row = template.compose(pack, m, a, tr)
    return pack, m, a, row, cm.build_input(pack, m, a, intent, row)


def comp(**over) -> Composition:
    base = dict(rationale="", creative_recommendations=[], proposed_tests=[], findings=[], extra_refs=[])
    base.update(over)
    return Composition(**base)


def test(**over) -> ProposedTest:
    base = dict(arms=["current", "new"], varied=["second sentence"], held_fixed=["audience"],
                decision_rule="Switch if cost per outcome falls and failures stay within the limit.")
    base.update(over)
    return ProposedTest(**base)


def rec(**over) -> CreativeRec:
    base = dict(ad_variant_id=None, element="copy", proposed_change="Say it plainly.", reference_kind="none",
                segment_id=None, copy_line=None, image_detail=None, new_creative=None, reason=None)
    base.update(over)
    return CreativeRec(**base)


def run_check(cid, c, intent=None):
    pack, m, a, row, inp = setup(cid, intent)
    tr = CaseTrace(cid)
    return row, cm.check(c, pack, row, inp, intent, a, tr), [i["code"] for i in tr.issues]


def main() -> int:
    # schema
    s = Composition.model_json_schema()
    for name, d in s.get("$defs", {}).items():
        assert d.get("additionalProperties") is False, name
        assert set(d["required"]) == set(d["properties"]), name

    # test cost on the two worked samples
    for cid, want in (("case_636", (50, 60, True)), ("case_637", (50, 30, False))):
        it = intent_for(cid)
        _, out, issues = run_check(cid, comp(proposed_tests=[test()]), it)
        pt = [x for x in out.comparisons if x["status"] == "proposed"]
        got = (pt[0]["estimated_cost_usd"], pt[0]["available_for_test_usd"], pt[0]["fits_budget"])
        assert got == want, (cid, got, want)
        assert pt[0]["comparison_id"] is None and "fits_deadline" not in pt[0], pt[0]
    facts = cm.test_cost(intent_for("case_637"), setup("case_637", intent_for("case_637"))[2])
    assert facts["shortfall_usd"] == 20 and facts["affordable_per_arm_usd"] == 15, facts

    # rationale: unbacked number -> template kept; backed -> model's
    row, out, issues = run_check("case_01", comp(rationale="Fund Boston text at $99 per order."))
    assert out.rationale == row.rationale and "compose_unbacked_number" in issues
    row, out, issues = run_check("case_01", comp(rationale="Fund Boston text with $55 and keep $15 unallocated."))
    assert out.rationale.startswith("Fund Boston text"), out.rationale

    # creative recommendations
    good = rec(ad_variant_id="ad_13", element="video opening", proposed_change="Open with the phone shot.",
               reference_kind="video_segment", segment_id="video-segment_02")
    _, out, issues = run_check("case_01", comp(creative_recommendations=[
        good,
        rec(ad_variant_id="ad_999"),                                                    # unknown ad
        rec(ad_variant_id="ad_13", reference_kind="video_segment", segment_id="video-segment_999"),
        rec(ad_variant_id="ad_13", reference_kind="copy_line", copy_line="Not in the copy."),
        rec(ad_variant_id="ad_13", proposed_change="Cut it to 7 seconds."),             # unbacked 7
    ]))
    assert len(out.creative_recommendations) == 1, out.creative_recommendations
    r0 = out.creative_recommendations[0]
    assert r0["reference"] == "00:03–00:04" and r0["source_id"] == "video-segment_02", r0
    assert any(x["source_id"] == "video-segment_02" for x in out.evidence_refs)
    assert issues.count("compose_unknown_id") == 2 and "compose_bad_reference" in issues and \
        "compose_unbacked_number" in issues, issues

    # a segment that belongs to another ad
    pack = setup("case_01", None)[0]
    other = next((v.segment_report_id for v in pack.video_segments
                  if cm._segment_ad(pack)[v.segment_report_id] != "ad_13"), None)
    if other:
        _, out, issues = run_check("case_01", comp(creative_recommendations=[
            rec(ad_variant_id="ad_13", reference_kind="video_segment", segment_id=other)]))
        assert not out.creative_recommendations and "compose_bad_reference" in issues

    # copy line that is in the copy
    ad = next(a for a in pack.ads if a.ad_copy)
    line = ad.ad_copy.split(".")[0]
    _, out, _ = run_check("case_01", comp(creative_recommendations=[
        rec(ad_variant_id=ad.ad_id, reference_kind="copy_line", copy_line=line)]))
    assert out.creative_recommendations and out.creative_recommendations[0]["reference"] == line

    # findings and extra refs
    row, out, issues = run_check("case_01", comp(
        findings=[Finding(comparison_id="ab-test_01", finding="Video was cheaper but missed the limit."),
                  Finding(comparison_id="ab-test_999", finding="x")],
        extra_refs=[Ref(source_id="video-segment_02", detail="phone shot"), Ref(source_id="nope_1", detail="x")]))
    an = next(x for x in out.comparisons if x.get("comparison_id") == "ab-test_01")
    assert an["finding"] == "Video was cheaper but missed the limit." and an["arms"], an
    assert any(x["source_id"] == "video-segment_02" for x in out.evidence_refs)
    assert not any(x["source_id"] == "nope_1" for x in out.evidence_refs)
    assert issues.count("compose_unknown_id") == 2, issues

    # deadline -> fits_deadline null
    it = intent_for("case_636", result_deadline=ResultDeadline(quote="q", date="2026-06-30"))
    _, out, _ = run_check("case_636", comp(proposed_tests=[test()]), it)
    pt = [x for x in out.comparisons if x["status"] == "proposed"][0]
    assert "fits_deadline" in pt and pt["fits_deadline"] is None, pt

    # timestamps
    assert cm._ms(3000) == "00:03" and cm._ms(7800) == "00:07.8" and cm._ms(65000) == "01:05"

    # image details: only a detail saved by the Creative Inspector for that ad is kept
    from skills.creative_inspect import skill as ci
    pack32 = setup("case_32", None)[0]
    img_ad = next(a for a in pack32.ads if a.media_path.lower().endswith(".jpg"))
    fake = {"segments": {}, "images": {img_ad.ad_id: {"details": ["One oolong cup on a wooden table"],
                                                      "on_image_text": None}}}
    real = ci.tags_for
    cm.tags_for = lambda pack, path=None: fake
    try:
        _, out, issues = run_check("case_32", comp(creative_recommendations=[
            rec(ad_variant_id=img_ad.ad_id, reference_kind="image_detail", image_detail="One oolong cup on a wooden table"),
            rec(ad_variant_id=img_ad.ad_id, reference_kind="image_detail", image_detail="A cat")]))
    finally:
        cm.tags_for = real
    assert [r["reference"] for r in out.creative_recommendations] == ["One oolong cup on a wooden table"], out
    assert "compose_bad_reference" in issues

    # test_only_if "settled count of zero" (graded cases): Python decides and enforces
    graded = {r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "marketing_requests.csv")}
    for cid, ad, met in (("case_55", "ad_46", True), ("case_232", "ad_102", False)):
        req = graded[cid]
        quote = f"Recommend a follow-up creative test for {ad} only if the current cohort has a settled count of zero."
        assert quote in req.question, cid
        it = Intent(summary="", markets_to_book=[], closures=[], min_confirmed_outcomes=None, test_pricing=None,
                    result_deadline=None, asks=[], missing_evidence=[],
                    conditions=[Condition(quote=quote, kind="test_only_if", ad_ids=[ad], number=None)])
        tr = CaseTrace(cid)
        pack = evidence.run(req, store, tr)
        m = ma.compute_metrics(pack, tr, it)
        a = ma.allocate(pack, m, tr, it)
        row = template.compose(pack, m, a, tr)
        conds = cm.test_conditions(it, pack)
        assert [c["met"] for c in conds] == [met], (cid, conds)
        assert '"test_conditions"' in cm.build_input(pack, m, a, it, row)
        with_test = row.model_copy(update={"comparisons": row.comparisons + [cm.proposed_test(
            ["a", "b"], ["x"], ["audience"], "Switch if it improves.", it, a)]})
        for start in (row, with_test):
            tr = CaseTrace(cid)
            out = cm.apply_test_conditions(start, row.rationale, it, pack, a, tr)
            n = sum(c.get("status") == "proposed" for c in out.comparisons)
            assert n == (1 if met else 0), (cid, start is with_test, n, out.comparisons)
            assert out.rationale.startswith(row.rationale)
        assert not cm.test_conditions(None, pack) and cm.apply_test_conditions(row, row.rationale, None, pack, a, tr) == row

    # derived follow-up numbers: the worked answers' own figures
    def derived(cid):
        pack, m, *_ = setup(cid, None)
        return derive.derived_facts(pack, m)
    d05 = derived("case_05")["placements"]
    assert {41.51, 28.57} <= {p.get("outcomes_per_100_usd") for p in d05}, d05             # case_05 rationale
    d34 = derived("case_34")["video_segments"]
    assert {5.28, 0.71} <= {s["cta_clicks_per_100_playbacks"] for s in d34}, d34          # case_34 rationale
    d27 = derived("case_27")["placements"]
    assert 42 in {p.get("value_at_stake_per_reversed_outcome") for p in d27}, d27          # case_27 rationale
    _, _, _, _, inp = setup("case_05", None)
    assert '"outcomes_per_100_usd": 41.51' in inp                                         # given to the model
    _, out, issues = run_check("case_05", comp(rationale="West Midlands brought 41.51 claims per $100."))
    assert out.rationale.startswith("West Midlands") and "compose_unbacked_number" not in issues, issues

    # new creative: scene, copy and CTA all present -> kept with the three parts; one empty -> dropped
    full = NewCreative(scene="A barista hands over the cup.", copy_text="Order ahead.", cta="Order now")
    _, out, issues = run_check("case_01", comp(creative_recommendations=[
        rec(element="new creative", proposed_change="A pickup-first video.", new_creative=full),
        rec(element="new creative", new_creative=NewCreative(scene="A cup.", copy_text="Order ahead.", cta=" "))]))
    assert len(out.creative_recommendations) == 1, out.creative_recommendations
    assert out.creative_recommendations[0]["proposed_change"] == (
        "A pickup-first video. Scene: A barista hands over the cup. Copy: Order ahead. CTA: Order now")
    assert "compose_brief_incomplete" in issues, issues
    brief_it = intent_for("case_01", asks=["allocate", "new_creative_brief"])
    _, _, issues = run_check("case_01", comp(creative_recommendations=[rec()]), brief_it)
    assert "compose_brief_missing" in issues, issues
    _, _, issues = run_check("case_01", comp(creative_recommendations=[rec(new_creative=full)]), brief_it)
    assert "compose_brief_missing" not in issues, issues

    # a test asked for and not proposed: logged, nothing written by Python
    pack, m, a, row, _ = setup("case_637", intent_for("case_637"))
    test_it = intent_for("case_637", asks=["allocate", "propose_test"])
    bare = row.model_copy(update={"comparisons": [c for c in row.comparisons if c.get("status") != "proposed"]})
    tr = CaseTrace("case_637")
    cm.check_test_asked(bare, test_it, pack, tr)
    assert [i["code"] for i in tr.issues] == ["compose_test_missing"], tr.issues
    tr = CaseTrace("case_637")
    cm.check_test_asked(bare, intent_for("case_637", asks=["allocate"]), pack, tr)
    assert not tr.issues, tr.issues

    print("PASS: composer schema strict, test cost on case_636/637, numbers, IDs, references, findings, "
          "extra refs, fits_deadline, image details, test conditions (case_55 met, case_232 unmet), "
          "derived numbers (case_05, 27, 34), new-creative brief, test asked but missing")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
