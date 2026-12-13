"""Model Composer: the row's text, written by the model and checked in Python.

The template (template.py) builds the full row first: every number, ID and a
plain rationale. The model (call_stage on [stages.compose]) then writes the
text fields from the same facts. Python checks each part on its own and keeps
the template's version of any part that fails; None from the model keeps the
whole template row (PLAN.md §3 step 11).

Checks (each drop is a trace issue with its code):
  compose_unbacked_number  a number not in the model's input (rule 1): the
                           rationale or a finding falls back to the template's;
                           a recommendation or proposed test is dropped
  compose_unknown_id       an ad, segment, comparison or source ID not in the
                           input -> that item is dropped
  compose_bad_reference    a segment not of that ad, a copy line not in that
                           ad's copy, or an image detail not among that ad's
                           saved details -> the recommendation is dropped
  compose_brief_incomplete a new creative with an empty scene, copy or CTA
                           (RULES.md #19) -> the recommendation is dropped
  compose_brief_missing    the question asks for a new creative and no
                           recommendation carries one (logged, nothing invented)
  compose_test_missing     the question asks for a test and none is proposed,
                           when no test condition rules it out (logged,
                           nothing invented)

Python adds, never the model:
  * the follow-up numbers in derived.py (per $100, per 100 playbacks, one
    outcome reversed, rate with one more event, margin to the limit, funnel
    shares), for every placement and segment, for the model to quote;
  * a new creative's "Scene: … Copy: … CTA: …" text, from its three fields;
  * a recommendation's `reference` (the segment's start-end, the copy line, or
    the image detail) and `source_id`, plus an evidence ref for it;
  * a proposed test's status, null comparison_id and cost fields (RULES.md #16):
    estimated_cost_usd = arms x per-arm price + one-time fees,
    available_for_test_usd = the unallocated budget, fits_budget. With a result
    deadline, fits_deadline is null: no evidence gives delivery and reporting
    times (user decision 2026-12-13).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from core.config import Config
from core.contracts import AllocationResult, CaseResult, EvidencePack, MetricsResult
from core.llm import LLMClient, UsageMeter, call_stage
from core.trace import CaseTrace
from skills.compose_plan.derived import derived_facts
from skills.compose_plan.schema import Composition
from skills.compose_plan.template import num
from skills.creative_inspect.skill import tags_for
from skills.metrics_allocation.skill import ab_results

if TYPE_CHECKING:
    from skills.parse_request.schema import Intent

INSTRUCTIONS = (Path(__file__).parent / "instructions.md").read_text(encoding="utf-8")
CACHE_KEY = "compose-v1"   # same static prefix for every case, so it can be cached
EPS = 1e-9
ALWAYS_ALLOWED = {0.0, 1.0, 2.0}   # "one test", "two arms", "0 outcomes" need no source
NOT_DROPS = {"compose_brief_missing", "compose_test_missing"}   # logged gaps, nothing removed


# ---------------------------------------------------------------- facts

def _r2(x: float) -> float:
    return round(x + 0.0, 2)


def test_cost(intent: "Intent | None", alloc: AllocationResult) -> dict | None:
    """Test cost facts from the question's prices (RULES.md #16). None: no prices asked about."""
    tp = intent.test_pricing if intent else None
    if tp is None:
        return None
    arms = tp.arms or 2
    per = tp.media_per_arm_usd if tp.media_per_arm_usd is not None else tp.min_media_per_arm_usd
    if per is None:
        return {"price_given": False, "price_in_missing_source": tp.price_in_missing_source}
    fees = sum(tp.one_time_fees_usd)
    est = _r2(arms * per + fees)
    avail = _r2(max(alloc.unallocated_usd, 0.0))
    facts = {"price_given": True, "arms": arms, "media_per_arm_usd": per,
             "per_arm_is_minimum": tp.media_per_arm_usd is None, "one_time_fees_usd": fees,
             "estimated_cost_usd": est, "available_for_test_usd": avail,
             "fits_budget": est <= avail + EPS,
             "affordable_per_arm_usd": _r2(max(avail - fees, 0.0) / arms)}
    if facts["fits_budget"]:
        facts["spare_usd"] = _r2(avail - est)
    else:
        facts["shortfall_usd"] = _r2(est - avail)
        facts["shortfall_per_arm_usd"] = _r2(per - facts["affordable_per_arm_usd"])
    return facts


def _ms(ms: int) -> str:
    """3000 -> '00:03', 7800 -> '00:07.8' (time from the start of the video)."""
    s = ms / 1000
    whole = int(s)
    frac = f"{s - whole:.3f}".rstrip("0").rstrip(".")[1:]
    return f"{whole // 60:02d}:{whole % 60:02d}{frac}"


def _segment_ad(pack: EvidencePack) -> dict[str, str]:
    by_delivery = {d.delivery_id: d.ad_id for d in pack.deliveries}
    return {v.segment_report_id: by_delivery.get(v.delivery_id) for v in pack.video_segments}


def _media(path: str) -> str:
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return {"mp4": "video", "mov": "video", "webm": "video", "jpg": "image", "jpeg": "image",
            "png": "image", "webp": "image", "gif": "image"}.get(ext, "unknown")


def build_input(pack: EvidencePack, metrics: MetricsResult, alloc: AllocationResult,
                intent: "Intent | None", row: CaseResult) -> str:
    """Everything the model may use. Every number it writes must appear here."""
    r = pack.request
    scopes = {s.scope_id: s for s in pack.scopes}
    seg_ad = _segment_ad(pack)
    seen_tags = tags_for(pack)   # Creative Inspector, read from tags.json; empty if not saved
    tests = []
    for cmp in ab_results(pack):
        rec = cmp["records"][-1]
        tests.append({
            "comparison_id": cmp["comparison_id"], "changed_element": rec.changed_element,
            "held_fixed": rec.held_fixed, "assignment_method": rec.assignment_method,
            "arms": [{"arm_id": a["arm_id"], "ad_ids": a["ad_ids"], "delivery_ids": a["delivery_ids"],
                      "spend_usd": num(a["spend_usd"]), "outcomes": a["outcomes"],
                      "primary": {"name": a["primary"].name, "value": num(a["primary"].value),
                                  "status": a["primary"].status},
                      "secondary": {"name": a["secondary"].name, "value": num(a["secondary"].value),
                                    "status": a["secondary"].status, "meets_limit": a["secondary"].meets_limit}}
                     for a in cmp["arms"]]})
    facts = {
        "question": r.question,
        "request": {"case_id": r.case_id, "as_of": str(r.as_of), "budget_usd": num(r.budget_usd),
                    "objective": r.objective, "success_event": r.success_event,
                    "outcome_value_usd": num(r.outcome_value_usd), "incentive_cost_usd": num(r.incentive_cost_usd),
                    "secondary": {"name": r.secondary_metric, "operator": r.secondary_operator,
                                  "limit_pct": num(r.secondary_limit_pct)}},
        "question_reading": (None if intent is None else
                             {"asks": intent.asks, "conditions": [c.quote for c in intent.conditions],
                              "missing_evidence": intent.missing_evidence,
                              "result_deadline": intent.result_deadline.date if intent.result_deadline else None,
                              "min_confirmed_outcomes": intent.min_confirmed_outcomes}),
        "plan": {"allocations": [{"ad_id": l.ad_id, "scope_id": l.scope_id,
                                  "region": scopes[l.scope_id].region if l.scope_id in scopes else None,
                                  "amount_usd": num(l.amount_usd), "limited_by": l.binding}
                                 for l in alloc.lines],
                 "unallocated_usd": num(alloc.unallocated_usd)},
        "placements": [{"ad_id": p.ad_id, "scope_id": p.scope_id,
                        "region": scopes[p.scope_id].region if p.scope_id in scopes else None,
                        "audience": scopes[p.scope_id].audience if p.scope_id in scopes else None,
                        "spend_usd": num(p.spend_usd), "outcomes": p.outcomes,
                        "primary": {"name": p.primary.name, "value": num(p.primary.value),
                                    "status": p.primary.status, "settles_on": str(p.primary.settles_on or "") or None},
                        "secondary": {"value": num(p.secondary.value), "status": p.secondary.status,
                                      "meets_limit": p.secondary.meets_limit,
                                      "settles_on": str(p.secondary.settles_on or "") or None},
                        "funded": any(l.ad_id == p.ad_id and l.scope_id == p.scope_id for l in alloc.lines),
                        "not_fundable_because": p.reasons}
                       for p in metrics.pairs],
        "derived": derived_facts(pack, metrics),
        "completed_tests": tests,
        "test_cost": test_cost(intent, alloc),
        **({"test_conditions": conds} if (conds := test_conditions(intent, pack)) else {}),
        "ads": [{"ad_id": a.ad_id, "copy": a.ad_copy, "cta": a.cta, "media": _media(a.media_path),
                 **({"image_shows": seen_tags["images"][a.ad_id]} if a.ad_id in seen_tags["images"] else {})}
                for a in pack.ads],
        "video_segments": [{"segment_id": v.segment_report_id, "ad_id": seg_ad.get(v.segment_report_id),
                            "start": _ms(v.segment_start_ms), "end": _ms(v.segment_end_ms),
                            "playbacks_at_start": v.playbacks_at_start, "playbacks_at_end": v.playbacks_at_end,
                            "cta_clicks": v.cta_clicks,
                            **({"shows": seen_tags["segments"][v.segment_report_id]}
                               if v.segment_report_id in seen_tags["segments"] else {})}
                           for v in pack.video_segments],
        "brief": pack.brief.text if pack.brief else None,
        "template_rationale": row.rationale,
    }
    return json.dumps(facts, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- checks

_NUM = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?")


def numbers(text: str) -> set[float]:
    return {round(float(m.replace(",", "")), 2) for m in _NUM.findall(text or "")}


def _unbacked(text: str, allowed: set[float]) -> list[float]:
    return sorted(numbers(text) - allowed)


def known_ids(pack: EvidencePack) -> set[str]:
    r = pack.request
    ids = {r.case_id, r.campaign_id}
    ids |= {s.scope_id for s in pack.scopes} | {a.ad_id for a in pack.ads} | {a.ad_id for a in pack.peer_ads}
    ids |= {d.delivery_id for d in pack.deliveries} | {o.report_id for o in pack.outcomes}
    ids |= {s.report_id for s in pack.secondaries} | {l.limit_id for l in pack.limits}
    ids |= {a.comparison_id for a in pack.ab_arms} | {a.arm_id for a in pack.ab_arms}
    ids |= {v.segment_report_id for v in pack.video_segments}
    return ids


def check(comp: Composition, pack: EvidencePack, row: CaseResult, model_input: str,
          intent: "Intent | None", alloc: AllocationResult, trace: CaseTrace) -> CaseResult:
    """Merge the checked parts of the model's text into the template row."""
    allowed = numbers(model_input) | ALWAYS_ALLOWED
    ids = known_ids(pack)
    ads = {a.ad_id: a for a in pack.ads}
    seg_ad = _segment_ad(pack)
    segs = {v.segment_report_id: v for v in pack.video_segments}
    refs = list(row.evidence_refs)

    def bad_numbers(where: str, text: str) -> bool:
        extra = _unbacked(text, allowed)
        if extra:
            trace.issue("compose_unbacked_number", f"{where}: {extra} not in the input")
        return bool(extra)

    # creative recommendations
    recs, briefs = [], 0
    for i, c in enumerate(comp.creative_recommendations):
        where = f"creative_recommendations[{i}]"
        if c.ad_variant_id is not None and c.ad_variant_id not in ads:
            trace.issue("compose_unknown_id", f"{where}: ad {c.ad_variant_id!r} is not a campaign ad; dropped")
            continue
        nc = c.new_creative
        brief = [] if nc is None else [nc.scene, nc.copy_text, nc.cta]
        if bad_numbers(where, " ".join([c.element, c.proposed_change, c.reason or ""] + brief)):
            continue
        change = c.proposed_change.strip()
        if nc is not None:
            missing = [n for n, v in zip(("scene", "copy", "CTA"), brief) if not v.strip()]
            if missing:
                trace.issue("compose_brief_incomplete", f"{where}: new creative without {', '.join(missing)}; dropped")
                continue
            change = f"{change} Scene: {nc.scene.strip()} Copy: {nc.copy_text.strip()} CTA: {nc.cta.strip()}"
        out = {"ad_variant_id": c.ad_variant_id, "element": c.element, "proposed_change": change}
        if c.reference_kind == "video_segment":
            if c.segment_id not in segs:
                trace.issue("compose_unknown_id", f"{where}: segment {c.segment_id!r} not in the input; dropped")
                continue
            if c.ad_variant_id is not None and seg_ad.get(c.segment_id) != c.ad_variant_id:
                trace.issue("compose_bad_reference", f"{where}: {c.segment_id} is not a segment of {c.ad_variant_id}; dropped")
                continue
            v = segs[c.segment_id]
            out["reference"] = f"{_ms(v.segment_start_ms)}–{_ms(v.segment_end_ms)}"
            out["source_id"] = c.segment_id
            refs.append({"source_id": c.segment_id,
                         "detail": f"{seg_ad.get(c.segment_id)} video {out['reference']}: {v.playbacks_at_start} "
                                   f"playbacks at start, {v.cta_clicks} CTA clicks"})
        elif c.reference_kind == "copy_line":
            ad = ads.get(c.ad_variant_id) if c.ad_variant_id else None
            line = (c.copy_line or "").strip()
            if ad is None or not line or line not in (ad.ad_copy or ""):
                trace.issue("compose_bad_reference", f"{where}: copy line {line!r} is not in the ad's copy; dropped")
                continue
            out["reference"] = line
            refs.append({"source_id": ad.ad_id, "detail": f"{ad.ad_id} copy: {line}"})
        elif c.reference_kind == "image_detail":
            shown = tags_for(pack)["images"].get(c.ad_variant_id or "", {}).get("details", [])
            detail = (c.image_detail or "").strip()
            if detail not in shown:
                trace.issue("compose_bad_reference", f"{where}: image detail {detail!r} is not a saved detail "
                                                     f"of {c.ad_variant_id}; dropped")
                continue
            out["reference"] = detail
            refs.append({"source_id": c.ad_variant_id, "detail": f"{c.ad_variant_id} image (read by the "
                                                                 f"Creative Inspector): {detail}"})
        if c.reason:
            out["reason"] = c.reason
        recs.append(out)
        briefs += nc is not None

    # completed tests: the model may rewrite each finding; arms, varied, held_fixed stay from the data
    comparisons = [dict(x) for x in row.comparisons]
    by_id = {x["comparison_id"]: x for x in comparisons if x.get("status") == "analyzed"}
    for i, f in enumerate(comp.findings):
        where = f"findings[{i}]"
        if f.comparison_id not in by_id:
            trace.issue("compose_unknown_id", f"{where}: comparison {f.comparison_id!r} not in the input; dropped")
            continue
        if not bad_numbers(where, f.finding):
            by_id[f.comparison_id]["finding"] = f.finding

    # proposed tests: Python adds status, null comparison_id and the cost fields
    for i, t in enumerate(comp.proposed_tests):
        where = f"proposed_tests[{i}]"
        if bad_numbers(where, " ".join(t.arms + t.varied + t.held_fixed + [t.decision_rule])):
            continue
        comparisons.append(proposed_test(t.arms, t.varied, t.held_fixed, t.decision_rule, intent, alloc))

    # extra refs
    seen = {(x["source_id"], x["detail"]) for x in refs}
    for i, r in enumerate(comp.extra_refs):
        if r.source_id not in ids:
            trace.issue("compose_unknown_id", f"extra_refs[{i}]: {r.source_id!r} not in the input; dropped")
            continue
        if bad_numbers(f"extra_refs[{i}]", r.detail) or (r.source_id, r.detail) in seen:
            continue
        seen.add((r.source_id, r.detail))
        refs.append({"source_id": r.source_id, "detail": r.detail})

    rationale = row.rationale
    if comp.rationale.strip() and not bad_numbers("rationale", comp.rationale):
        rationale = comp.rationale.strip()

    if briefs == 0 and _asked(intent, "new_creative_brief"):
        trace.issue("compose_brief_missing", "the question asks for a new creative; no recommendation carries "
                                             "a scene, copy and CTA")

    return row.model_copy(update={"creative_recommendations": recs, "comparisons": comparisons,
                                  "evidence_refs": refs, "rationale": rationale})


def _asked(intent: "Intent | None", ask: str) -> bool:
    return intent is not None and ask in intent.asks


def check_test_asked(row: CaseResult, intent: "Intent | None", pack: EvidencePack, trace: CaseTrace) -> None:
    """The question asks for a test and the row proposes none: log it (Python writes no test
    of its own here). Not when a test condition the question sets is unmet: then none is right."""
    if not _asked(intent, "propose_test") or any(c.get("status") == "proposed" for c in row.comparisons):
        return
    conds = test_conditions(intent, pack)
    if conds and not any(c["met"] for c in conds):
        return
    trace.issue("compose_test_missing", "the question asks for a test; none is proposed")


def proposed_test(arms: list[str], varied: list[str], held_fixed: list[str], decision_rule: str,
                  intent: "Intent | None", alloc: AllocationResult) -> dict:
    """A proposed test row: status, null comparison_id, and the cost fields from Python (RULES.md #16)."""
    out = {"status": "proposed", "comparison_id": None, "arms": arms, "varied": varied,
           "held_fixed": held_fixed, "decision_rule": decision_rule}
    cost = test_cost(intent, alloc)
    if cost and cost.get("price_given"):
        out.update(estimated_cost_usd=num(cost["estimated_cost_usd"]),
                   available_for_test_usd=num(cost["available_for_test_usd"]),
                   fits_budget=cost["fits_budget"])
    if intent is not None and intent.result_deadline is not None and intent.result_deadline.date:
        out["fits_deadline"] = None   # no delivery/reporting times in the evidence (COMPROMISES S11-C2)
    return out


# ---------------------------------------------------------------- tests the question allows only on a condition

_SETTLED_ZERO = re.compile(r"settled count of zero", re.I)


def test_conditions(intent: "Intent | None", pack: EvidencePack) -> list[dict]:
    """Conditions the question puts on a follow-up test, decided in Python from the reports.

    Only one wording occurs in the data (20 graded cases): "Recommend a follow-up creative
    test for ad_X only if the current cohort has a settled count of zero". It is met when,
    for every delivery of ad_X in the case's eligible scopes, the latest outcome report for
    the success event by as_of has a count of 0 and has settled (no settles_on after as_of).
    The metrics cannot say this: a zero count makes cost per outcome unavailable. Other
    test_only_if wordings are left to the model."""
    out = []
    r = pack.request
    eligible = {s.scope_id for s in pack.scopes if s.eligible == 1}
    for c in (intent.conditions if intent is not None else []):
        if c.kind != "test_only_if" or not _SETTLED_ZERO.search(c.quote):
            continue
        for ad in c.ad_ids:
            dls = [d for d in pack.deliveries if d.ad_id == ad and d.scope_id in eligible]
            met, why = True, f"{ad}'s count is a settled zero by as_of {r.as_of}"
            if not dls:
                met, why = False, f"{ad} has no delivery in this case's eligible scopes"
            for d in dls:
                reps = [o for o in pack.outcomes if o.delivery_id == d.delivery_id
                        and o.event == r.success_event and o.stage == "outcome"]
                last = max(reps, key=lambda o: (o.reported_on, o.report_id)) if reps else None
                if last is None:
                    met, why = False, f"{ad} has no outcome report for {d.delivery_id} by as_of"
                elif last.count is None or (last.settles_on and last.settles_on > r.as_of):
                    met, why = False, (f"{ad}'s count is still pending ({last.report_id}"
                                       + (f", settles {last.settles_on}" if last.settles_on else "") + ")")
                elif last.count > 0:
                    met, why = False, f"{ad} has {last.count} confirmed outcomes ({last.report_id}), not zero"
                if not met:
                    break
            out.append({"ad_id": ad, "condition": c.quote, "met": met, "why": why})
    return out


def apply_test_conditions(row: CaseResult, template_rationale: str, intent: "Intent | None",
                          pack: EvidencePack, alloc: AllocationResult, trace: CaseTrace) -> CaseResult:
    """Enforce test_conditions on the composed row: no proposed test when a condition is unmet;
    one (Python-written) when it is met and the model proposed none. When Python changes the
    tests, the rationale goes back to the template's, plus one sentence on the condition."""
    conds = test_conditions(intent, pack)
    if not conds:
        return row
    request = pack.request
    comparisons = [dict(c) for c in row.comparisons]
    proposed = [c for c in comparisons if c.get("status") == "proposed"]
    met = [c for c in conds if c["met"]]
    rationale = row.rationale
    if not met and proposed:
        comparisons = [c for c in comparisons if c.get("status") != "proposed"]
        trace.issue("compose_test_condition_unmet",
                    f"{len(proposed)} proposed test(s) dropped: {conds[0]['why']}; the question allows a test only then")
        rationale = (f"{template_rationale} The question allows a follow-up creative test for {conds[0]['ad_id']} "
                     f"only after a settled count of zero; {conds[0]['why']}, so no test is proposed now.")
    elif met and not proposed:
        for c in met:
            ad = c["ad_id"]
            sec = f"{request.secondary_metric} stays {request.secondary_operator} {num(request.secondary_limit_pct)}%"
            comparisons.append(proposed_test(
                [f"current {ad} creative", f"revised {ad} creative"], ["creative"],
                ["audience", "placement", "offer", "spend per arm"],
                f"Switch to the revised creative if it records confirmed {request.success_event} outcomes at a "
                f"better {request.objective.replace('_', ' ')} and {sec} once both arms settle.", intent, alloc))
            trace.decide("compose_test_condition_added", f"{c['why']}: the question's condition is met; "
                                                         f"Python added the follow-up test for {ad}")
        rationale = (f"{template_rationale} The question's condition for a follow-up creative test is met "
                     f"({'; '.join(c['why'] for c in met)}), so a test is proposed.")
    return row.model_copy(update={"comparisons": comparisons, "rationale": rationale})


# ---------------------------------------------------------------- stage

def run(pack: EvidencePack, metrics: MetricsResult, alloc: AllocationResult, intent: "Intent | None",
        row: CaseResult, trace: CaseTrace, *, client: LLMClient, meter: UsageMeter,
        config: Config) -> CaseResult:
    with trace.stage("compose_model") as st:
        model_input = build_input(pack, metrics, alloc, intent, row)
        comp = call_stage(client=client, meter=meter, config=config, stage="compose",
                          instructions=INSTRUCTIONS, input=model_input, schema=Composition,
                          trace=trace, cache_key=CACHE_KEY)
        if comp is None:
            st["summary"] = {"used": "template", "reason": "model stage fell back"}
            out = apply_test_conditions(row, row.rationale, intent, pack, alloc, trace)
            check_test_asked(out, intent, pack, trace)
            return out
        before = len(trace.issues)
        out = check(comp, pack, row, model_input, intent, alloc, trace)
        out = apply_test_conditions(out, row.rationale, intent, pack, alloc, trace)
        check_test_asked(out, intent, pack, trace)
        new = [i["code"] for i in trace.issues[before:]]
        st["summary"] = {"rationale": "model" if out.rationale != row.rationale else "template",
                         "creative_recommendations": len(out.creative_recommendations),
                         "proposed_tests": sum(c.get("status") == "proposed" for c in out.comparisons),
                         "dropped": sum(c not in NOT_DROPS for c in new),
                         **({"missing": [c for c in new if c in NOT_DROPS]} if set(new) & NOT_DROPS else {})}
    return out
