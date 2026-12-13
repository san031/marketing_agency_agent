"""Deterministic composer: builds the output row from computed results.

In v1.0 this is the whole composer. From v1.1 the model-based composer
writes the text fields (creative recommendations, proposed tests,
rationale), and this module still provides the numeric fields and serves as
the fallback when a model call fails.
"""
from __future__ import annotations

import re

from core.contracts import AllocationResult, CaseResult, EvidencePack, MetricsResult, PairMetrics
from core.trace import CaseTrace
from skills.metrics_allocation.skill import ab_results


def num(x):
    """Emit whole numbers as ints so the JSON reads 55, not 55.0."""
    if x is None:
        return None
    return int(x) if float(x).is_integer() else x


def metric_entry(p: PairMetrics) -> dict:
    s = p.secondary
    return {
        "ad_variant_id": p.ad_id,
        "scope": {"scope_id": p.scope_id},
        "primary": {"name": p.primary.name, "value": num(p.primary.value), "unit": p.primary.unit,
                    "status": p.primary.status},
        "secondary": {"name": s.name, "value": num(s.value), "unit": s.unit, "status": s.status,
                      "operator": s.operator, "limit": num(s.limit), "meets_limit": s.meets_limit},
    }


def _held_fixed(text: str) -> list[str]:
    m = re.search(r"shared (.+?)\.", text)
    if not m:
        return []
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(1))
    return [p.strip() for p in parts if p.strip()]


def _varied(text: str) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=\.)\s+", text) if s.strip()]
    changed = [s for s in sentences if "changed" in s.lower()]
    return [changed[-1].rstrip(".")] if changed else []


def _arm_text(arm: dict) -> str:
    p, s = arm["primary"], arm["secondary"]
    pv = f"{p.name} {num(p.value)}" if p.value is not None else f"{p.name} {p.status}"
    sv = f"{s.name} {num(s.value)}%" if s.value is not None else f"{s.name} {s.status}"
    ok = {True: "meets", False: "misses", None: "cannot be checked against"}[s.meets_limit]
    return (f"{arm['arm_id']} ({', '.join(arm['ad_ids'])}; ${num(arm['spend_usd'])} spend, "
            f"{arm['outcomes'] if arm['outcomes'] is not None else 'pending'} outcomes): {pv}, {sv}, {ok} the limit")


def compose(pack: EvidencePack, metrics: MetricsResult, alloc: AllocationResult, trace: CaseTrace) -> CaseResult:
    with trace.stage("compose_template") as st:
        req = pack.request
        allocations = [{"ad_variant_id": l.ad_id, "scope": {"scope_id": l.scope_id},
                        "allocation_usd": num(l.amount_usd)} for l in alloc.lines]
        decision_metrics = [metric_entry(p) for p in metrics.pairs]

        comparisons = []
        for cmp in ab_results(pack):
            recs = cmp["records"]
            treat = recs[-1]
            comparisons.append({
                "status": "analyzed",
                "comparison_id": cmp["comparison_id"],
                "arms": [a["arm_id"] for a in cmp["arms"]],
                "varied": _varied(treat.changed_element),
                "held_fixed": _held_fixed(treat.held_fixed),
                "finding": "; ".join(_arm_text(a) for a in cmp["arms"]) + ".",
            })

        refs = [{"source_id": req.case_id,
                 "detail": f"${num(req.budget_usd)} budget; {req.secondary_metric} {req.secondary_operator} "
                           f"{num(req.secondary_limit_pct)}%; as_of {req.as_of}"}]
        if pack.brief:
            refs.append({"source_id": req.campaign_id, "detail": f"campaign brief {pack.brief.path}"})
        funded = {(l.ad_id, l.scope_id) for l in alloc.lines}
        seen = set()
        # Value sources (the request, signed booking terms) get their own refs below,
        # not an "outcomes" label.
        cited_elsewhere = {req.case_id} | {b.limit_id for b in pack.bookings}
        for p in metrics.pairs:
            if (p.ad_id, p.scope_id) not in funded and "secondary_fails_limit" not in p.reasons:
                continue
            for sid in p.primary.source_ids:
                if sid not in seen and sid not in cited_elsewhere:
                    seen.add(sid)
                    refs.append({"source_id": sid, "detail": f"{p.ad_id}@{p.scope_id} outcomes ({p.primary.formula})"})
            for sid in p.secondary.source_ids:
                if sid not in seen:
                    seen.add(sid)
                    refs.append({"source_id": sid, "detail": f"{p.ad_id}@{p.scope_id} {p.secondary.name} {p.secondary.formula}"})
        # Booking terms first, so the chosen booking is cited with its signed text.
        for b in pack.bookings:
            if b.limit_id not in seen:
                seen.add(b.limit_id)
                refs.append({"source_id": b.limit_id, "detail": f"{b.ad_id}@{b.scope_id} signed terms: {b.quote}"})
        for l in alloc.lines:
            for sid in l.source_ids:
                if sid not in seen:
                    seen.add(sid)
                    refs.append({"source_id": sid, "detail": f"cap for {l.ad_id}@{l.scope_id}"})
        # Terms read from the question are cited to the request itself (RULES.md #20).
        for c in pack.shared_caps:
            refs.append({"source_id": req.case_id, "detail": c.quote})
        for quote in dict.fromkeys(u.quote for u in pack.unit_values):
            refs.append({"source_id": req.case_id, "detail": quote})
        # Conditions read from the question by the Parser (v1.1), cited to the request.
        if metrics.min_confirmed_outcomes is not None:
            refs.append({"source_id": req.case_id,
                         "detail": f"question requires at least {metrics.min_confirmed_outcomes} confirmed outcomes"})
        for note in alloc.closed_notes:
            refs.append({"source_id": req.case_id, "detail": f"closed in the question: {note}"})
        for c in comparisons:
            refs.append({"source_id": c["comparison_id"], "detail": "completed comparison"})

        parts = []
        for l in alloc.lines:
            p = next(x for x in metrics.pairs if x.ad_id == l.ad_id and x.scope_id == l.scope_id)
            parts.append(f"Fund {l.ad_id} in {l.scope_id} with ${num(l.amount_usd)} "
                         f"({p.primary.name} {num(p.primary.value)}, {p.secondary.name} {num(p.secondary.value)}%; "
                         f"limited by {l.binding.replace('_', ' ')}).")
        if alloc.booking_notes:
            parts.append("Only one whole booking can be made: " + "; ".join(alloc.booking_notes) + ".")
        failing = [p for p in metrics.pairs if "secondary_fails_limit" in p.reasons]
        if failing:
            parts.append("Not funded because they miss the secondary limit: "
                         + ", ".join(f"{p.ad_id}@{p.scope_id} ({num(p.secondary.value)}%)" for p in failing) + ".")
        pending = [p for p in metrics.pairs if any(r.endswith("_pending") for r in p.reasons)]
        if pending:
            parts.append("Pending at cutoff: " + ", ".join(f"{p.ad_id}@{p.scope_id}" for p in pending) + ".")
        # From the question's Intent (v1.1); empty without one, so v1.0 text is unchanged.
        below = [p for p in metrics.pairs if "below_min_outcomes" in p.reasons]
        if below:
            parts.append(f"Below the question's minimum of {metrics.min_confirmed_outcomes} confirmed outcomes: "
                         + ", ".join(f"{p.ad_id}@{p.scope_id} ({p.outcomes})" for p in below) + ".")
        if alloc.closed_notes:
            parts.append("Closed in the question, not funded: " + "; ".join(alloc.closed_notes) + ".")
        if alloc.unallocated_usd > 0:
            parts.append(f"${num(alloc.unallocated_usd)} stays unallocated.")
        if not alloc.lines:
            if alloc.booking_notes:
                lead = "No signed booking qualifies."
            elif below or alloc.closed_notes:   # v1.1: the question's own conditions also block funding
                lead = ("No eligible placement meets the secondary limit and the question's conditions "
                        "with room to spend.")
            else:
                lead = "No eligible placement meets the secondary limit with room to spend."
            parts.insert(0, lead)

        result = CaseResult(
            case_id=req.case_id,
            allocations=allocations,
            unallocated_budget_usd=num(alloc.unallocated_usd),
            decision_metrics=decision_metrics,
            creative_recommendations=[],
            comparisons=comparisons,
            evidence_refs=refs,
            rationale=" ".join(parts),
        )
        st["summary"] = {"allocations": len(allocations), "metrics": len(decision_metrics),
                         "comparisons": len(comparisons), "refs": len(refs)}
    return result
