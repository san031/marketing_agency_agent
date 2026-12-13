"""Metrics and allocation skill (Python only, deterministic).

Rules, as worked out from the sample plans:

Metrics, for each campaign ad in each eligible scope (deliveries pooled):
  * Outcome count: the latest report for the request's success_event per
    delivery, reported on or before as_of. A report with a null count is
    pending; no report at all is unavailable.
  * Primary metric by objective:
      cost_per_outcome       spend / outcomes                   (lower is better)
      max_confirmed_outcomes outcomes, ranked by outcomes / spend
      net_value              outcomes * (value - incentive) - spend,
                             ranked by net value / spend
  * Secondary metric: the latest report of the request's secondary_metric per
    delivery, as a percentage. A null numerator is pending; a zero
    denominator or no report is unavailable.
  * A pair is fundable only when both metrics are confirmed and the secondary
    metric meets the request's limit.

Allocation (greedy):
  * Rank fundable pairs by rank_score, best first.
  * Give each pair min(scope cap room if present, ad-limit room if present,
    room left in a question-stated shared cap covering the ad, budget left)
    (RULES.md #28, #31a). An empty scope cap means no scope-level cap, never $0.
    The ad limit in force is the latest one reported and effective by as_of;
    a remaining_capacity limit is converted to dollars at the pair's cost per
    outcome.
  * Whatever is left is unallocated.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from core.contracts import (
    AdLimit,
    AllocationLine,
    AllocationResult,
    EvidencePack,
    Metric,
    MetricsResult,
    PairMetrics,
    SecondaryMetric,
)
from core.trace import CaseTrace

EPS = 1e-9


def r2(x: float) -> float:
    return round(x + 0.0, 2)


def _latest(reports: list, key_ok) -> Optional[object]:
    candidates = [r for r in reports if key_ok(r)]
    if not candidates:
        return None
    return max(candidates, key=lambda r: (r.reported_on, r.report_id))


# --------------------------------------------------------------------------
# metrics
# --------------------------------------------------------------------------


def _outcome_count(pack: EvidencePack, delivery_ids: list[str]):
    """Return (total or None, status, source_ids, settles_on)."""
    ev = pack.request.success_event
    total, sources, status, settles = 0, [], "confirmed", None
    for did in delivery_ids:
        rep = _latest(
            [o for o in pack.outcomes if o.delivery_id == did],
            lambda o: o.event == ev and o.stage == "outcome",
        )
        if rep is None:
            return None, "unavailable", sources, None
        sources.append(rep.report_id)
        if rep.count is None:
            status, settles = "pending", rep.settles_on
            continue
        total += rep.count
    if status == "pending":
        return None, "pending", sources, settles
    return total, "confirmed", sources, None


def _secondary(pack: EvidencePack, delivery_ids: list[str]) -> SecondaryMetric:
    req = pack.request
    base = dict(
        name=req.secondary_metric,
        unit="percent",
        operator=req.secondary_operator,
        limit=req.secondary_limit_pct,
    )
    num = den = 0
    sources: list[str] = []
    for did in delivery_ids:
        rep = _latest(
            [s for s in pack.secondaries if s.delivery_id == did],
            lambda s: s.metric == req.secondary_metric,
        )
        if rep is None:
            return SecondaryMetric(**base, status="unavailable", source_ids=sources,
                                   formula="no secondary report by as_of")
        sources.append(rep.report_id)
        if rep.numerator is None:
            return SecondaryMetric(**base, status="pending", source_ids=sources,
                                   denominator=rep.denominator, settles_on=rep.settles_on,
                                   formula=f"numerator pending, settles {rep.settles_on}")
        num += rep.numerator
        den += rep.denominator or 0
    if den == 0:
        return SecondaryMetric(**base, status="unavailable", source_ids=sources,
                               numerator=num, denominator=den, formula="denominator is zero")
    value = r2(100.0 * num / den)
    raw = 100.0 * num / den
    meets = raw <= req.secondary_limit_pct + EPS if req.secondary_operator == "<=" else raw >= req.secondary_limit_pct - EPS
    return SecondaryMetric(**base, value=value, status="confirmed", meets_limit=meets,
                           numerator=num, denominator=den, source_ids=sources,
                           formula=f"{num} / {den} * 100")


def _primary(pack: EvidencePack, spend: float, outcomes, o_status, o_sources, settles):
    req = pack.request
    obj = req.objective
    unit = "count" if obj == "max_confirmed_outcomes" else "USD"
    if o_status != "confirmed":
        return Metric(name=obj, unit=unit, status=o_status, source_ids=o_sources,
                      settles_on=settles, formula="outcome count not settled"), None
    if obj == "cost_per_outcome":
        if outcomes == 0:
            return Metric(name=obj, unit=unit, status="unavailable", source_ids=o_sources,
                          formula="zero outcomes"), None
        cpo = spend / outcomes
        return Metric(name=obj, value=r2(cpo), unit=unit, status="confirmed", source_ids=o_sources,
                      formula=f"{spend:g} / {outcomes}"), -cpo
    if obj == "max_confirmed_outcomes":
        score = outcomes / spend if spend > 0 else None
        return Metric(name=obj, value=outcomes, unit=unit, status="confirmed", source_ids=o_sources,
                      formula=f"{outcomes} confirmed outcomes"), score
    # net_value
    if req.outcome_value_usd is None:
        return Metric(name=obj, unit=unit, status="unavailable", source_ids=o_sources,
                      formula="no outcome value in the request"), None
    per = req.outcome_value_usd - (req.incentive_cost_usd or 0.0)
    net = outcomes * per - spend
    score = net / spend if spend > 0 else None
    return Metric(name=obj, value=r2(net), unit=unit, status="confirmed", source_ids=o_sources,
                  formula=f"{outcomes} * {per:g} - {spend:g}"), score


def compute_metrics(pack: EvidencePack, trace: CaseTrace) -> MetricsResult:
    with trace.stage("metrics") as st:
        eligible = {s.scope_id for s in pack.scopes if s.eligible == 1}
        campaign_ads = {a.ad_id for a in pack.ads}
        groups: dict[tuple[str, str], list] = defaultdict(list)
        for dl in pack.deliveries:
            if dl.scope_id in eligible and dl.ad_id in campaign_ads:
                groups[(dl.ad_id, dl.scope_id)].append(dl)

        pairs: list[PairMetrics] = []
        for (ad_id, scope_id), dls in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            dids = [d.delivery_id for d in sorted(dls, key=lambda d: d.delivery_id)]
            spend = sum(d.spend_usd for d in dls)
            outcomes, o_status, o_sources, settles = _outcome_count(pack, dids)
            primary, score = _primary(pack, spend, outcomes, o_status, o_sources, settles)
            secondary = _secondary(pack, dids)
            reasons = []
            if primary.status != "confirmed":
                reasons.append(f"primary_{primary.status}")
            if secondary.status != "confirmed":
                reasons.append(f"secondary_{secondary.status}")
            elif secondary.meets_limit is False:
                reasons.append("secondary_fails_limit")
            fundable = not reasons and score is not None
            pairs.append(PairMetrics(ad_id=ad_id, scope_id=scope_id, delivery_ids=dids, spend_usd=spend,
                                     outcomes=outcomes, primary=primary, secondary=secondary,
                                     rank_score=score, fundable=fundable, reasons=reasons))
            if fundable:
                trace.decide("pair_fundable",
                             f"{ad_id}@{scope_id}: {primary.name}={primary.value}, "
                             f"{secondary.name}={secondary.value}% {secondary.operator} {secondary.limit}",
                             ad_id=ad_id, scope_id=scope_id)
            else:
                trace.decide("pair_not_fundable", f"{ad_id}@{scope_id}: {', '.join(reasons)}",
                             ad_id=ad_id, scope_id=scope_id)
        st["summary"] = {"pairs": len(pairs), "fundable": sum(p.fundable for p in pairs)}
    return MetricsResult(pairs=pairs)


# --------------------------------------------------------------------------
# allocation
# --------------------------------------------------------------------------


def _limit_in_force(pack: EvidencePack, ad_id: str, scope_id: str) -> Optional[AdLimit]:
    cands = [l for l in pack.limits if l.ad_id == ad_id and l.scope_id == scope_id]
    if not cands:
        return None
    return max(cands, key=lambda l: (l.effective_on, l.reported_on, l.limit_id))


def _limit_dollars(lim: AdLimit, pair: PairMetrics) -> Optional[float]:
    caps = []
    if lim.max_spend_usd is not None:
        caps.append(lim.max_spend_usd)
    if lim.remaining_capacity is not None and pair.outcomes:
        caps.append(lim.remaining_capacity * pair.spend_usd / pair.outcomes)
    return min(caps) if caps else None


def allocate(pack: EvidencePack, metrics: MetricsResult, trace: CaseTrace) -> AllocationResult:
    with trace.stage("allocation") as st:
        budget = max(pack.request.budget_usd, 0.0)
        left = budget
        # Room for a pair = min(scope cap if present, ad limit in force if present,
        # room left in a question-stated shared cap covering the ad, budget left).
        # An empty scope cap means no scope-level cap, never $0 (RULES.md #28).
        scope_room = {s.scope_id: (s.max_spend_usd if s.max_spend_usd is not None else float("inf"))
                      for s in pack.scopes if s.eligible == 1}
        for sid in sorted(k for k, v in scope_room.items() if v == float("inf")):
            trace.decide("scope_cap_missing", f"{sid} has no scope cap: no scope-level limit (rule 28)",
                         scope_id=sid)
        shared_room = {i: c.cap_usd for i, c in enumerate(pack.shared_caps)}

        ranked = sorted((p for p in metrics.pairs if p.fundable),
                        key=lambda p: (-p.rank_score, -(p.outcomes or 0), p.scope_id, p.ad_id))
        lines: list[AllocationLine] = []
        notes: list[str] = []
        for p in ranked:
            lim = _limit_in_force(pack, p.ad_id, p.scope_id)
            lim_room = _limit_dollars(lim, p) if lim else None
            room = {"scope_cap": scope_room.get(p.scope_id, 0.0), "budget": left}
            if lim_room is not None:
                room["ad_limit"] = lim_room
            groups = [i for i, c in enumerate(pack.shared_caps) if p.ad_id in c.ad_ids]
            if groups:
                room["shared_cap"] = min(shared_room[i] for i in groups)
            binding = min(room, key=room.get)
            amount = r2(max(min(room.values()), 0.0))
            sources = [p.scope_id] + ([lim.limit_id] if lim else [])
            if amount <= 0:
                trace.decide("pair_skipped", f"{p.ad_id}@{p.scope_id}: no room ({binding} exhausted)",
                             ad_id=p.ad_id, scope_id=p.scope_id)
                continue
            lines.append(AllocationLine(ad_id=p.ad_id, scope_id=p.scope_id, amount_usd=amount,
                                        binding=binding, source_ids=sources))
            scope_room[p.scope_id] -= amount
            for i in groups:
                shared_room[i] -= amount
            left = r2(left - amount)
            trace.decide("allocated", f"${amount:g} to {p.ad_id}@{p.scope_id}, stopped by {binding}",
                         ad_id=p.ad_id, scope_id=p.scope_id, amount_usd=amount)
            if left <= 0:
                break
        if left > 0:
            notes.append(f"${left:g} unallocated: no remaining fundable placement had room")
            trace.decide("unallocated", notes[-1], amount_usd=left)
        st["summary"] = {"lines": len(lines), "allocated": r2(budget - left), "unallocated": left}
    return AllocationResult(lines=lines, unallocated_usd=left, notes=notes)


# --------------------------------------------------------------------------
# completed A/B comparisons (arm-level results, used by the composer)
# --------------------------------------------------------------------------


def ab_results(pack: EvidencePack) -> list[dict]:
    by_cmp: dict[str, list] = defaultdict(list)
    for a in pack.ab_arms:
        by_cmp[a.comparison_id].append(a)
    results = []
    for cid, arms in sorted(by_cmp.items()):
        arm_rows = []
        for arm_id in sorted({a.arm_id for a in arms}):
            dids = sorted({a.delivery_id for a in arms if a.arm_id == arm_id})
            dls = [d for d in pack.deliveries if d.delivery_id in dids]
            spend = sum(d.spend_usd for d in dls)
            outcomes, o_status, o_sources, settles = _outcome_count(pack, dids)
            primary, _ = _primary(pack, spend, outcomes, o_status, o_sources, settles)
            secondary = _secondary(pack, dids)
            arm_rows.append({
                "arm_id": arm_id,
                "delivery_ids": dids,
                "ad_ids": sorted({d.ad_id for d in dls}),
                "spend_usd": spend,
                "outcomes": outcomes,
                "primary": primary,
                "secondary": secondary,
            })
        results.append({"comparison_id": cid, "arms": arm_rows, "records": arms})
    return results
