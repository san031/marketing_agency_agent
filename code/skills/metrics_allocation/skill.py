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

Bookings (PLAN.md §3 step 5): when an ad limit in force signs a whole block or
a full-budget reservation (skills/evidence/booking_terms.py), the case funds at
most one booking at exactly its price instead of the greedy fill.

The question's Intent (v1.1, PLAN.md §3 step 9; None means v1.0 behaviour):
  * min_confirmed_outcomes: "Require at least N confirmed outcomes before
    funding an unproven option" -> a pair with fewer than N confirmed outcomes
    is not fundable (reason below_min_outcomes). Checked per pair.
  * closures: a closed region's scopes get a $0 cap (every scope of the region,
    even ones the closure did not list: user decision 2026-12-13, S6-C3); a
    closed ad gets $0 in the closure's scopes, or in every scope if it names
    none.
  * markets_to_book is not applied (user decision 2026-12-13): it is in the
    trace only and never limits funding.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import TYPE_CHECKING, Optional

from core.contracts import (
    AdLimit,
    AllocationLine,
    AllocationResult,
    Booking,
    EvidencePack,
    Metric,
    MetricsResult,
    PairMetrics,
    SecondaryMetric,
)
from core.trace import CaseTrace

if TYPE_CHECKING:
    from skills.parse_request.schema import Intent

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


def _unit_value(pack: EvidencePack, ad_id: Optional[str]) -> tuple[Optional[float], list[str]]:
    """Value per outcome: the request's column, else the ad's signed contribution
    (finance terms in its ad limit, or terms stated in the question)."""
    if pack.request.outcome_value_usd is not None:
        return pack.request.outcome_value_usd, []
    for b in pack.bookings:
        if b.ad_id == ad_id and b.contribution_usd is not None:
            return b.contribution_usd, [b.limit_id]
    for u in pack.unit_values:
        if u.ad_id == ad_id:
            return u.value_usd, [pack.request.case_id]
    return None, []


def _primary(pack: EvidencePack, spend: float, outcomes, o_status, o_sources, settles, ad_id: Optional[str] = None):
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
    value, value_sources = _unit_value(pack, ad_id)
    if value is None:
        return Metric(name=obj, unit=unit, status="unavailable", source_ids=o_sources,
                      formula="no outcome value in the request"), None
    per = value - (req.incentive_cost_usd or 0.0)
    net = outcomes * per - spend
    score = net / spend if spend > 0 else None
    return Metric(name=obj, value=r2(net), unit=unit, status="confirmed", source_ids=o_sources + value_sources,
                  formula=f"{outcomes} * {per:g} - {spend:g}"), score


def compute_metrics(pack: EvidencePack, trace: CaseTrace, intent: "Intent | None" = None) -> MetricsResult:
    min_outcomes = intent.min_confirmed_outcomes if intent else None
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
            primary, score = _primary(pack, spend, outcomes, o_status, o_sources, settles, ad_id)
            secondary = _secondary(pack, dids)
            reasons = []
            if primary.status != "confirmed":
                reasons.append(f"primary_{primary.status}")
            if secondary.status != "confirmed":
                reasons.append(f"secondary_{secondary.status}")
            elif secondary.meets_limit is False:
                reasons.append("secondary_fails_limit")
            if min_outcomes is not None and outcomes is not None and outcomes < min_outcomes:
                reasons.append("below_min_outcomes")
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
        if min_outcomes is not None:
            st["summary"]["min_confirmed_outcomes"] = min_outcomes
    return MetricsResult(pairs=pairs, min_confirmed_outcomes=min_outcomes)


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


def booking_projection(b: Booking, p: PairMetrics, incentive: float) -> tuple[Optional[int], Optional[float]]:
    """Projected whole outcomes for the booking price, and net value for a reservation.

    Outcomes = floor(price / historical spend * historical outcomes), as both
    question wordings state. Net = outcomes * (contribution - incentive) - price.
    """
    if p.outcomes is None or p.spend_usd <= 0:
        return None, None
    projected = math.floor(b.price_usd * p.outcomes / p.spend_usd + EPS)
    if b.contribution_usd is None:
        return projected, None
    return projected, r2(projected * (b.contribution_usd - incentive) - b.price_usd)


def closed_places(pack: EvidencePack, intent: "Intent | None") -> tuple[dict, dict]:
    """Scopes and (ad, scope) pairs the question closes, each mapped to the closure's quote.

    A region closure closes every scope of that region in the case, not only the
    scope_ids it lists (user decision 2026-12-13, S6-C3). An ad closure closes the
    ad in the closure's scopes, or in every scope if the closure names none.
    """
    scopes: dict[str, str] = {}
    pairs: dict[tuple[str, str], str] = {}
    if intent is None:
        return scopes, pairs
    all_ids = [s.scope_id for s in pack.scopes]
    for c in intent.closures:
        where = set(c.scope_ids) | {s.scope_id for s in pack.scopes if c.region and s.region == c.region}
        if c.ad_ids:
            for ad in c.ad_ids:
                for sid in sorted(where) or all_ids:
                    pairs.setdefault((ad, sid), c.quote)
        else:
            for sid in where:
                scopes.setdefault(sid, c.quote)
    return scopes, pairs


def _is_closed(ad_id: str, scope_id: str, closed: tuple[dict, dict]) -> bool:
    return scope_id in closed[0] or (ad_id, scope_id) in closed[1]


def _allocate_booking(pack: EvidencePack, metrics: MetricsResult, trace: CaseTrace,
                      budget: float, scope_room: dict, shared_room: dict,
                      closed: tuple[dict, dict] = ({}, {})) -> AllocationResult:
    """At most one whole booking at its signed price (blocks: most projected
    outcomes; reservations: highest positive projected net value)."""
    incentive = pack.request.incentive_cost_usd or 0.0
    pairs = {(p.ad_id, p.scope_id): p for p in metrics.pairs}
    cands, notes = [], []
    for b in pack.bookings:
        p = pairs.get((b.ad_id, b.scope_id))
        if p is None:
            continue
        projected, net = booking_projection(b, p, incentive)
        what = (f"{b.ad_id} in {b.scope_id}: whole {b.kind} at ${b.price_usd:g} projects {projected} outcomes"
                + (f", net {'-' if net < 0 else ''}${abs(net):g}" if net is not None else ""))
        room = min([budget, scope_room.get(b.scope_id, 0.0)]
                   + [shared_room[i] for i, c in enumerate(pack.shared_caps) if b.ad_id in c.ad_ids])
        why = None
        if not p.fundable:
            why = ", ".join(p.reasons) or "not fundable"
        elif _is_closed(b.ad_id, b.scope_id, closed):
            why = "closed in the question"
        elif projected is None:
            why = "no outcome history to project from"
        elif b.price_usd > room + EPS:
            why = f"price is above the ${room:g} room"
        elif b.kind == "reservation" and (net is None or net <= 0):
            why = "net value is not positive"
        notes.append(what + (f" (not bookable: {why})" if why else ""))
        trace.decide("booking_projection", notes[-1], ad_id=b.ad_id, scope_id=b.scope_id,
                     projected_outcomes=projected, net_usd=net)
        if why is None:
            score = net if b.kind == "reservation" else projected
            cands.append((-score, b.price_usd, b.ad_id, b))
    lines: list[AllocationLine] = []
    if cands:
        b = min(cands)[3]
        lines.append(AllocationLine(ad_id=b.ad_id, scope_id=b.scope_id, amount_usd=r2(b.price_usd),
                                    binding="booking", source_ids=[b.scope_id, b.limit_id]))
        trace.decide("allocated", f"${b.price_usd:g} to {b.ad_id}@{b.scope_id}: one whole {b.kind}",
                     ad_id=b.ad_id, scope_id=b.scope_id, amount_usd=b.price_usd)
    left = r2(budget - sum(l.amount_usd for l in lines))
    result_notes = []
    if left > 0:
        result_notes.append(f"${left:g} unallocated: only one whole booking can be made"
                            if lines else f"${left:g} unallocated: no booking qualifies")
        trace.decide("unallocated", result_notes[-1], amount_usd=left)
    return AllocationResult(lines=lines, unallocated_usd=left, notes=result_notes, booking_notes=notes)


def allocate(pack: EvidencePack, metrics: MetricsResult, trace: CaseTrace,
             intent: "Intent | None" = None) -> AllocationResult:
    with trace.stage("allocation") as st:
        return _allocate(pack, metrics, trace, intent, st)


def _allocate(pack: EvidencePack, metrics: MetricsResult, trace: CaseTrace,
              intent: "Intent | None", st: dict) -> AllocationResult:
    closed = closed_places(pack, intent)
    closed_notes = ([f"{sid} ({q})" for sid, q in sorted(closed[0].items())]
                    + [f"{ad}@{sid} ({q})" for (ad, sid), q in sorted(closed[1].items())])
    for sid, quote in sorted(closed[0].items()):
        trace.decide("scope_closed", f"{sid}: closed in the question ({quote!r}); $0 cap", scope_id=sid)
    for (ad, sid), quote in sorted(closed[1].items()):
        trace.decide("ad_closed", f"{ad}@{sid}: closed in the question ({quote!r}); $0 limit",
                     ad_id=ad, scope_id=sid)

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
    for sid in closed[0]:
        if sid in scope_room:
            scope_room[sid] = 0.0   # a closed market is a $0 scope cap
    shared_room = {i: c.cap_usd for i, c in enumerate(pack.shared_caps)}
    if pack.bookings:
        res = _allocate_booking(pack, metrics, trace, budget, scope_room, shared_room, closed)
        res.closed_notes = closed_notes
        st["summary"] = {"mode": "one_booking", "lines": len(res.lines),
                         "allocated": r2(budget - res.unallocated_usd), "unallocated": res.unallocated_usd}
        return res

    ranked =sorted((p for p in metrics.pairs if p.fundable),
                    key=lambda p: (-p.rank_score, -(p.outcomes or 0), p.scope_id, p.ad_id))
    lines: list[AllocationLine] = []
    notes: list[str] = []
    for p in ranked:
        if _is_closed(p.ad_id, p.scope_id, closed):
            trace.decide("pair_skipped", f"{p.ad_id}@{p.scope_id}: closed in the question ($0)",
                         ad_id=p.ad_id, scope_id=p.scope_id)
            continue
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
    return AllocationResult(lines=lines, unallocated_usd=left, notes=notes, closed_notes=closed_notes)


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
            ad_ids = sorted({d.ad_id for d in dls})
            primary, _ = _primary(pack, spend, outcomes, o_status, o_sources, settles,
                                  ad_ids[0] if len(ad_ids) == 1 else None)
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
