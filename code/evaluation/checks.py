"""Evaluator checks: one case, from evidence retrieval to the recommendation ($0, no model calls).

Independent of the pipeline: it shares only the data loader (data/store.py) and
recomputes what it checks straight from the dataset tables. Three outcomes per check:

  fail    the plan breaks a documented rule (budget, eligibility, caps, limit, cutoff, made-up IDs)
  review  the evaluator disagrees or cannot confirm; a person should look
  note    for the record only; does not change the verdict

Areas follow problem_statement.md "evaluation.md": evidence, reasoning, decision.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

TOL_ABS, TOL_REL = 0.011, 0.005   # metric values are rounded to 2 decimals in the output


@dataclass
class Finding:
    area: str      # evidence | reasoning | decision | trace
    level: str     # fail | review | note
    code: str
    detail: str


@dataclass
class Verdict:
    case_id: str
    findings: list[Finding] = field(default_factory=list)
    counts: dict = field(default_factory=dict)

    def add(self, area: str, level: str, code: str, detail: str) -> None:
        self.findings.append(Finding(area, level, code, detail))

    @property
    def verdict(self) -> str:
        levels = {f.level for f in self.findings}
        return "FAIL" if "fail" in levels else "REVIEW" if "review" in levels else "PASS"

    def area(self, name: str) -> str:
        bad = [f for f in self.findings if f.area == name and f.level != "note"]
        return "ok" if not bad else ", ".join(sorted({f.code for f in bad}))


# ---------------------------------------------------------------- helpers

def _norm(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().strip('"').lower()


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(TOL_ABS, TOL_REL * abs(b))


_TIME = re.compile(r"^\s*(\d+):(\d{2}(?:\.\d+)?)\s*[–-]\s*(\d+):(\d{2}(?:\.\d+)?)\s*$")


def parse_window(ref: str) -> Optional[tuple[int, int]]:
    """'00:03–00:04' -> (3000, 4000); '00:33.011–00:34.61' -> (33011, 34610); else None."""
    m = _TIME.match(ref or "")
    if not m:
        return None
    return (round((int(m[1]) * 60 + float(m[2])) * 1000), round((int(m[3]) * 60 + float(m[4])) * 1000))


class Index:
    """Lookups over the whole dataset, built once."""

    def __init__(self, store, tags_path=None):
        self.store = store
        self.deliveries = {d.delivery_id: d for d in store.deliveries}
        self.outcomes = {o.report_id: o for o in store.outcomes}
        self.secondaries = {s.report_id: s for s in store.secondaries}
        self.limits = {lim.limit_id: lim for lim in store.limits}
        self.segments = {v.segment_report_id: v for v in store.segments}
        self.scopes = {s.scope_id: s for s in store.scopes}
        self.arms: dict[str, list] = {}
        for a in store.ab_arms:
            self.arms.setdefault(a.comparison_id, []).append(a)
        self.image_details: dict[str, list[str]] = {}   # media_path -> details (Creative Inspector)
        if tags_path and tags_path.exists():
            media = json.loads(tags_path.read_text(encoding="utf-8")).get("media", {})
            for path, m in media.items():
                if m.get("kind") == "image":
                    self.image_details[path] = m.get("details", [])


# ---------------------------------------------------------------- independent recompute

def latest(reports: list, as_of: date):
    seen = [r for r in reports if r.reported_on <= as_of]
    return max(seen, key=lambda r: (r.reported_on, r.report_id)) if seen else None


def recompute_pair(ix: Index, req, ad_id: str, scope_id: str) -> dict:
    """Primary and secondary for one (ad, scope), from the raw tables: deliveries that ran by
    as_of, and for each the latest outcome / secondary report by as_of. A report not yet
    settled, or with no count, makes the pair pending."""
    st, as_of = ix.store, req.as_of
    dls = [d for d in st.deliveries_by_scope.get(scope_id, []) if d.ad_id == ad_id and d.delivery_date <= as_of]
    out = {"deliveries": [d.delivery_id for d in dls], "spend": sum(d.spend_usd for d in dls)}
    if not dls:
        out.update(primary_status="unavailable", secondary_status="unavailable")
        return out

    def pool(kind: str):
        status, parts = "confirmed", []
        for d in dls:
            if kind == "outcome":
                reps = [o for o in st.outcomes_by_delivery.get(d.delivery_id, [])
                        if o.event == req.success_event and o.stage == "outcome"]
            else:
                reps = [s for s in st.secondaries_by_delivery.get(d.delivery_id, []) if s.metric == req.secondary_metric]
            r = latest(reps, as_of)
            if r is None:
                return "unavailable", []
            value_missing = r.count is None if kind == "outcome" else r.numerator is None or r.denominator is None
            if value_missing or (r.settles_on and r.settles_on > as_of):
                status = "pending"
            parts.append(r)
        return status, parts

    p_status, p_reps = pool("outcome")
    out["primary_status"] = p_status
    if p_status == "confirmed":
        n = sum(r.count for r in p_reps)
        out["outcomes"] = n
        if req.objective == "cost_per_outcome":
            out["primary"] = out["spend"] / n if n else None
        elif req.objective == "max_confirmed_outcomes":
            out["primary"] = n
        elif req.outcome_value_usd is not None:
            out["primary"] = n * (req.outcome_value_usd - (req.incentive_cost_usd or 0)) - out["spend"]
    s_status, s_reps = pool("secondary")
    out["secondary_status"] = s_status
    if s_status == "confirmed":
        den = sum(r.denominator for r in s_reps)
        out["secondary"] = 100 * sum(r.numerator for r in s_reps) / den if den else None
    return out


def passes(value: Optional[float], op: str, limit: float) -> Optional[bool]:
    if value is None:
        return None
    return value <= limit + 1e-9 if op == "<=" else value >= limit - 1e-9


# ---------------------------------------------------------------- the case

ASKS_TEST = re.compile(r"\b(sketch|propose|design|plan|set up|outline|recommend)\b[^.]{0,80}\btest\b", re.I)
SETTLED_ZERO_TEST = re.compile(r"follow-up creative test for (ad_\d+) only if the current cohort has a settled count of zero", re.I)
PER_ARM_PRICE = re.compile(r"\$\s?\d[\d,.]*[^.]{0,40}\bper[- ]arm\b|\bper[- ]arm\b[^.]{0,40}\$\s?\d", re.I)


def evaluate(ix: Index, req, row: dict, trace: Optional[dict]) -> Verdict:
    st, cid, as_of = ix.store, req.case_id, req.as_of
    v = Verdict(cid)
    allocs = json.loads(row["allocations_json"])
    metrics = json.loads(row["decision_metrics_json"])
    creatives = json.loads(row["creative_recommendations_json"])
    comps = json.loads(row["comparisons_json"])
    refs = json.loads(row["evidence_refs_json"])
    unalloc = float(row["unallocated_budget_usd"])

    scopes = {s.scope_id: s for s in st.case_scopes(cid)}
    case_dls = {d.delivery_id: d for s in scopes for d in st.deliveries_by_scope.get(s, []) if d.delivery_date <= as_of}
    campaign_ads = {d.ad_id for d in case_dls.values() if d.ad_id in st.ads and st.ads[d.ad_id].ad_source == "campaign"}
    v.counts = {"allocations": len(allocs), "metrics": len(metrics), "creatives": len(creatives),
                "comparisons": len(comps), "refs": len(refs)}

    # ------------------------------------------------ evidence
    cited = {r["source_id"] for r in refs}
    for r in refs:
        sid = r["source_id"]
        scope_of, when, kind = None, None, None
        if sid == cid or sid == req.campaign_id:
            continue
        if sid in ix.outcomes or sid in ix.secondaries:
            rep = ix.outcomes.get(sid) or ix.secondaries.get(sid)
            kind = "outcome" if sid in ix.outcomes else "secondary"
            scope_of, when = ix.deliveries[rep.delivery_id].scope_id, rep.reported_on
            same = ([o for o in st.outcomes_by_delivery.get(rep.delivery_id, []) if o.event == rep.event]
                    if kind == "outcome" else
                    [s for s in st.secondaries_by_delivery.get(rep.delivery_id, []) if s.metric == rep.metric])
            newest = latest(same, as_of)
            if newest is not None and when <= as_of and newest.report_id != sid:
                v.add("evidence", "fail", "superseded_report",
                      f"{sid} cited, but {newest.report_id} for the same delivery is later and visible by {as_of}")
        elif sid in ix.segments:
            seg = ix.segments[sid]
            scope_of, when = ix.deliveries[seg.delivery_id].scope_id, seg.reported_on
        elif sid in ix.deliveries:
            scope_of, when = ix.deliveries[sid].scope_id, ix.deliveries[sid].delivery_date
        elif sid in ix.limits:
            lim = ix.limits[sid]
            scope_of, when = lim.scope_id, lim.reported_on
            if lim.effective_on > as_of:
                v.add("evidence", "note", "limit_not_yet_effective", f"{sid} cited; effective {lim.effective_on}")
        elif sid in ix.scopes:
            scope_of = sid
        elif sid in ix.arms:
            arms = ix.arms[sid]
            if not any(a.delivery_id in case_dls for a in arms):
                v.add("evidence", "note", "ref_other_case", f"{sid} has no arm delivered in this case's scopes")
            when = min(a.reported_on for a in arms)
        elif sid in st.ads:
            if sid not in {d.ad_id for d in case_dls.values()}:
                v.add("evidence", "note", "ref_other_case", f"ad {sid} did not run in this case's scopes by as_of")
        else:
            v.add("evidence", "fail", "unknown_source", f"{sid} is not a record in the dataset")
            continue
        if scope_of is not None and scope_of not in scopes:
            v.add("evidence", "note", "ref_other_case", f"{sid} belongs to {scope_of}, not a scope of {cid}")
        if when is not None and when > as_of:
            v.add("evidence", "fail", "after_cutoff", f"{sid} dated {when}, after as_of {as_of}")
    if cid not in cited:
        v.add("evidence", "review", "request_not_cited", "the request itself is not cited")
    if req.campaign_id not in cited:
        v.add("evidence", "note", "brief_not_cited", f"brief {req.campaign_id} not cited")
    elif req.campaign_id not in st.briefs:
        v.add("evidence", "fail", "brief_missing", f"no brief file for {req.campaign_id}")
    for a in allocs:
        if a["scope"]["scope_id"] not in cited:
            v.add("evidence", "note", "funded_scope_not_cited", f"{a['scope']['scope_id']} funded but not cited")

    # ------------------------------------------------ reasoning: metrics recomputed
    eligible = {s for s, sc in scopes.items() if sc.eligible == 1}
    expected_pairs = {(d.ad_id, d.scope_id) for d in case_dls.values() if d.ad_id in campaign_ads and d.scope_id in eligible}
    listed = set()
    recomputed: dict[tuple, dict] = {}
    for m in metrics:
        key = (m["ad_variant_id"], m["scope"]["scope_id"])
        listed.add(key)
        if key[1] not in eligible:
            v.add("reasoning", "review", "metric_ineligible_scope", f"{key[0]}@{key[1]} listed but the scope is not eligible")
        rc = recompute_pair(ix, req, *key)
        recomputed[key] = rc
        p, s = m["primary"], m["secondary"]
        if p.get("status") == "confirmed" and rc["primary_status"] == "confirmed" and p.get("value") is not None \
                and rc.get("primary") is not None and not _close(p["value"], rc["primary"]):
            v.add("reasoning", "review", "primary_mismatch",
                  f"{key[0]}@{key[1]} {p['name']} {p['value']} vs recomputed {rc['primary']:.2f}")
        if s.get("status") == "confirmed" and rc["secondary_status"] == "confirmed" and s.get("value") is not None \
                and rc.get("secondary") is not None and not _close(s["value"], rc["secondary"]):
            v.add("reasoning", "review", "secondary_mismatch",
                  f"{key[0]}@{key[1]} {s['name']} {s['value']} vs recomputed {rc['secondary']:.2f}")
        if s.get("name") != req.secondary_metric:
            v.add("reasoning", "fail", "wrong_secondary_metric", f"{key[0]}@{key[1]}: {s.get('name')} vs {req.secondary_metric}")
        if s.get("meets_limit") is not None and s.get("value") is not None \
                and passes(s["value"], s.get("operator", req.secondary_operator), s.get("limit", req.secondary_limit_pct)) != s["meets_limit"]:
            v.add("reasoning", "fail", "meets_limit_wrong", f"{key[0]}@{key[1]}: {s['value']} {s.get('operator')} {s.get('limit')} "
                                                            f"but meets_limit {s['meets_limit']}")
        if p.get("status") == "confirmed" and rc["primary_status"] in ("pending", "unavailable"):
            v.add("reasoning", "review", "status_disagrees", f"{key[0]}@{key[1]} primary confirmed; recomputed {rc['primary_status']}")
    for key in sorted(expected_pairs - listed):
        v.add("reasoning", "review", "pair_not_reported", f"{key[0]}@{key[1]} ran in an eligible scope but is not in decision_metrics")

    # ------------------------------------------------ reasoning: creative claims
    case_ads = {a: st.ads[a] for a in campaign_ads}
    for i, c in enumerate(creatives):
        ad = c.get("ad_variant_id")
        if ad is not None and ad not in case_ads and ad not in st.ads:
            v.add("reasoning", "fail", "creative_unknown_ad", f"creative[{i}] names {ad}, not in the dataset")
            continue
        ref = c.get("reference")
        if not ref:
            continue
        window = parse_window(ref)
        if window:
            segs = [ix.segments[s] for s in ix.segments
                    if ix.deliveries[ix.segments[s].delivery_id].ad_id == ad
                    and ix.segments[s].delivery_id in case_dls and ix.segments[s].reported_on <= as_of
                    and abs(ix.segments[s].segment_start_ms - window[0]) <= 1
                    and abs(ix.segments[s].segment_end_ms - window[1]) <= 1]
            if not segs:
                v.add("reasoning", "fail", "timestamp_unbacked", f"creative[{i}] {ad} {ref}: no matching segment report by as_of")
            elif not any(s.segment_report_id in cited for s in segs):
                v.add("reasoning", "review", "timestamp_not_cited", f"creative[{i}] {ad} {ref}: segment not in evidence_refs")
            continue
        a = st.ads.get(ad) if ad else None
        copy_ok = a is not None and _norm(ref) in _norm(f"{a.ad_copy or ''} {a.cta or ''}")
        image_ok = a is not None and any(_norm(ref) == _norm(d) for d in ix.image_details.get(a.media_path, []))
        if not (copy_ok or image_ok):
            v.add("reasoning", "review", "reference_unbacked",
                  f"creative[{i}] {ad}: reference {ref[:60]!r} is not in the ad's copy or saved image details")

    # ------------------------------------------------ reasoning: comparisons
    proposed = [c for c in comps if c.get("status") == "proposed"]
    for i, c in enumerate(comps):
        if c.get("status") == "analyzed":
            arms = ix.arms.get(c.get("comparison_id") or "", [])
            seen = [a for a in arms if a.delivery_id in case_dls and a.reported_on <= as_of]
            if not seen:
                v.add("reasoning", "fail", "comparison_unbacked", f"{c.get('comparison_id')}: no arm in this case by as_of")
            elif not set(c.get("arms", [])) <= {a.arm_id for a in arms}:
                v.add("reasoning", "fail", "arm_unknown", f"{c.get('comparison_id')}: arms {c.get('arms')} not recorded")
            if not (c.get("finding") or "").strip():
                v.add("reasoning", "review", "finding_empty", f"{c.get('comparison_id')}: no finding")
        elif c.get("status") == "proposed":
            if c.get("comparison_id") is not None:
                v.add("reasoning", "fail", "proposed_has_id", f"proposed test carries comparison_id {c['comparison_id']}")
            if not (c.get("decision_rule") or "").strip():
                v.add("reasoning", "review", "no_decision_rule", "proposed test without a decision_rule")
            if c.get("estimated_cost_usd") is not None:
                if c.get("available_for_test_usd") is not None and not _close(c["available_for_test_usd"], unalloc):
                    v.add("reasoning", "fail", "test_budget_wrong",
                          f"available_for_test_usd {c['available_for_test_usd']} vs unallocated {unalloc}")
                if c.get("fits_budget") is not None and c.get("available_for_test_usd") is not None and \
                        c["fits_budget"] != (c["estimated_cost_usd"] <= c["available_for_test_usd"] + 1e-9):
                    v.add("reasoning", "fail", "fits_budget_wrong",
                          f"{c['estimated_cost_usd']} vs {c['available_for_test_usd']} but fits_budget {c['fits_budget']}")
            if "fits_deadline" in c and c["fits_deadline"] is None:
                v.add("reasoning", "note", "fits_deadline_null", "result date given; timing not computed (COMPROMISES S11-C2)")
        else:
            v.add("reasoning", "fail", "bad_status", f"comparison[{i}] status {c.get('status')!r}")
    q = req.question
    cond = SETTLED_ZERO_TEST.search(q)
    if cond:   # "Recommend a follow-up creative test for ad_X only if the current cohort has a settled count of zero"
        ad = cond.group(1)
        stats = [recompute_pair(ix, req, ad, s) for s in eligible]
        stats = [s for s in stats if s["deliveries"]]
        settled_zero = bool(stats) and all(s["primary_status"] == "confirmed" and s.get("outcomes") == 0 for s in stats)
        detail = ", ".join(f"{s['primary_status']} {s.get('outcomes')}" for s in stats) or "no delivery"
        if settled_zero and not proposed:
            v.add("reasoning", "fail", "conditional_test_missing",
                  f"{ad} has a settled count of zero by as_of ({detail}); the question asks for a follow-up test, none proposed")
        elif not settled_zero and proposed:
            v.add("reasoning", "fail", "conditional_test_unmet",
                  f"{ad} count is not a settled zero by as_of ({detail}); the question allows a test only then")
    elif ASKS_TEST.search(q) and not proposed:
        v.add("reasoning", "review", "test_asked_not_proposed", "the question asks for a test; none proposed")
    if PER_ARM_PRICE.search(q) and proposed and not any(c.get("estimated_cost_usd") is not None for c in proposed):
        v.add("reasoning", "review", "test_cost_missing", "the question prices the test per arm; no estimated_cost_usd")

    # ------------------------------------------------ decision
    total = sum(a["allocation_usd"] for a in allocs)
    if not _close(total + unalloc, req.budget_usd) or abs(total + unalloc - req.budget_usd) > 0.01:
        v.add("decision", "fail", "budget_not_reconciled", f"{total} + {unalloc} != {req.budget_usd}")
    by_scope: dict[str, float] = {}
    for a in allocs:
        ad, sid, amt = a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]
        by_scope[sid] = by_scope.get(sid, 0) + amt
        if amt <= 0:
            v.add("decision", "fail", "non_positive_line", f"{ad}@{sid} {amt}")
        if sid not in scopes:
            v.add("decision", "fail", "scope_not_in_case", f"{sid} is not a scope of {cid}")
            continue
        if scopes[sid].eligible != 1:
            v.add("decision", "fail", "scope_ineligible", f"{sid} is not eligible")
        if ad not in campaign_ads:
            v.add("decision", "fail", "not_campaign_ad", f"{ad} is a peer ad or did not run in this case by as_of")
        elif not any(d.ad_id == ad and d.scope_id == sid for d in case_dls.values()):
            v.add("decision", "review", "no_history_in_scope", f"{ad} has no delivery in {sid} by as_of")
        lims = [lim for lim in st.limits_by_scope.get(sid, []) if lim.ad_id == ad and lim.reported_on <= as_of
                and lim.effective_on <= as_of and lim.max_spend_usd is not None]
        if lims:
            lim = max(lims, key=lambda x: (x.effective_on, x.reported_on, x.limit_id))
            if amt > lim.max_spend_usd + 0.005:
                v.add("decision", "fail", "ad_limit_exceeded", f"{ad}@{sid} {amt} > {lim.limit_id} {lim.max_spend_usd}")
        m = next((x for x in metrics if x["ad_variant_id"] == ad and x["scope"]["scope_id"] == sid), None)
        if m is None:
            v.add("decision", "review", "funded_without_metrics", f"{ad}@{sid} funded but not in decision_metrics")
        elif m["secondary"].get("meets_limit") is not True:
            v.add("decision", "fail", "secondary_not_met", f"{ad}@{sid} funded with meets_limit {m['secondary'].get('meets_limit')}")
        rc = recomputed.get((ad, sid)) or recompute_pair(ix, req, ad, sid)
        if rc["secondary_status"] == "confirmed" and passes(rc.get("secondary"), req.secondary_operator, req.secondary_limit_pct) is False:
            v.add("decision", "fail", "secondary_fails_recomputed",
                  f"{ad}@{sid} recomputed {req.secondary_metric} {rc['secondary']:.2f} fails {req.secondary_operator} {req.secondary_limit_pct}")
        elif rc["secondary_status"] != "confirmed":
            v.add("decision", "review", "funded_unconfirmed_secondary", f"{ad}@{sid} secondary recomputed as {rc['secondary_status']}")
    for sid, amt in by_scope.items():
        cap = scopes[sid].max_spend_usd if sid in scopes else None
        if cap is not None and amt > cap + 0.005:
            v.add("decision", "fail", "scope_cap_exceeded", f"{sid} {amt} > cap {cap}")

    # objective: an unfunded pair that beats a funded one, or money left while a passing pair has room
    def better(x: float, y: float) -> bool:
        return x < y - 1e-9 if req.objective == "cost_per_outcome" else x > y + 1e-9
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"] for a in allocs}
    ok_pairs = {(m["ad_variant_id"], m["scope"]["scope_id"]): m["primary"]["value"] for m in metrics
                if m["secondary"].get("meets_limit") is True and m["primary"].get("status") == "confirmed"
                and m["primary"].get("value") is not None and m["scope"]["scope_id"] in eligible}
    explained = _explained_pairs(trace)
    for key, val in ok_pairs.items():
        if key in funded or _is_explained(key, explained):
            continue
        sid = key[1]
        cap = scopes[sid].max_spend_usd
        room_scope = None if cap is None else cap - by_scope.get(sid, 0)
        if room_scope is not None and room_scope <= 0.005:
            continue
        lims = [lim for lim in st.limits_by_scope.get(sid, []) if lim.ad_id == key[0] and lim.reported_on <= as_of
                and lim.effective_on <= as_of and lim.max_spend_usd is not None]
        if lims and max(lims, key=lambda x: (x.effective_on, x.reported_on, x.limit_id)).max_spend_usd <= 0.005:
            continue
        worse = [f for f in funded if f in ok_pairs and better(val, ok_pairs[f])]
        if worse or unalloc > 0.005:
            v.add("decision", "review", "objective_unexplained",
                  f"{key[0]}@{key[1]} passes the limit ({val}) and is unfunded"
                  + (f"; funded instead: {', '.join(f'{a}@{s}' for a, s in worse)}" if worse else f"; ${unalloc:g} left unallocated")
                  + "; no reason found in the trace")

    # ------------------------------------------------ trace
    if trace is None:
        v.add("trace", "review", "trace_missing", "no trace for this case")
    else:
        stages = [s.get("stage") for s in trace.get("stages", [])]
        for need in ("evidence", "metrics", "allocation", "validate"):
            if need not in stages:
                v.add("trace", "review", "stage_missing", f"trace has no {need} stage")
        bad = [s for s in trace.get("stages", []) if s.get("status") not in ("ok", None)]
        for s in bad:
            v.add("trace", "note", "stage_status", f"{s.get('stage')}: {s.get('status')}")
        for i in trace.get("issues", []):
            level = "fail" if i["code"] in VALIDATOR_FAIL else "note"
            v.add("trace", level, i["code"], i["detail"][:160])
    return v


# validator issue codes that mean a broken plan (code/skills/validate/skill.py)
VALIDATOR_FAIL = {"budget_not_reconciled", "scope_ineligible", "scope_cap_exceeded", "ad_limit_exceeded",
                  "shared_cap_exceeded", "pair_not_fundable", "ad_not_campaign_ad", "json_not_array_of_objects",
                  "booking_split", "booking_net_not_positive", "closed_in_question", "below_min_outcomes"}


def _explained_pairs(trace: Optional[dict]) -> set:
    """(ad, scope) pairs the allocation trace gives a reason for not funding (cap reached, closed,
    below a minimum, booking, shared cap...)."""
    out, shared_ads = set(), set()
    if not trace:
        return out
    for d in trace.get("decisions", []):
        code, text = d.get("code", ""), d.get("detail", "")
        if code in SKIP_CODES:
            out.update(re.findall(r"(ad_\d+)@(scope_\d+)", text))
            out.update((ad, sid) for ad, sid in re.findall(r"(ad_\d+) in (scope_\d+)", text))
        if code == "shared_cap":
            shared_ads.update(re.findall(r"ad_\d+", text))
    if shared_ads:
        out.update(("*" + ad, "*") for ad in shared_ads)   # marker: any scope of a shared-cap ad
    return out


# allocation decisions that give a reason for leaving a pair unfunded
SKIP_CODES = {"pair_skipped", "booking_terms", "booking_projection", "scope_closed", "ad_closed"}


def _is_explained(key: tuple, explained: set) -> bool:
    return key in explained or ("*" + key[0], "*") in explained
