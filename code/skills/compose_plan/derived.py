"""Follow-up numbers a question may ask for, computed in Python for the Composer.

The model may not calculate (instructions rule 1), so a question that asks for
"claims per $100" or "CTA clicks per 100 playbacks" used to end in a template
rationale (compose_unbacked_number). This module computes the same set of
numbers for every placement and every video segment, whatever the question
asks; the model quotes the ones the question needs. Nothing here changes a
metric, an allocation or the template row, so --no-llm output is unchanged.

Formulas (the worked answers confirm the first three):
  outcomes_per_100_usd               outcomes / spend * 100                  (case_05: 41.51)
  cta_clicks_per_100_playbacks       cta_clicks / playbacks_at_start * 100   (case_34: 5.28, 0.71)
  value_at_stake_per_reversed_outcome  value per outcome - incentive         (case_27: $42)
  net_value_if_one_outcome_reversed  net value - (value - incentive)
  net_value_per_usd                  net value / spend
  cost_per_outcome_if_one_outcome_reversed  spend / (outcomes - 1)
  secondary rate with one more event (numerator + 1) / denominator * 100, same denominator
  margin_to_limit_pp                 how far inside the limit the rate is, in percentage
                                     points (negative: outside it)
  max_additional_events_within_limit for a "<=" limit, the most further numerator events
                                     that keep the rate within it, same denominator
  outcome share of a funnel step     outcomes / funnel count * 100, per funnel event
All values are rounded to 2 decimals, as the metrics are.
"""
from __future__ import annotations

import math

from core.contracts import EvidencePack, MetricsResult
from skills.metrics_allocation.skill import _latest, _unit_value, r2

EPS = 1e-9


def _funnel_shares(pack: EvidencePack, delivery_ids: list[str], outcomes: int) -> list[dict]:
    """Outcome share of each funnel step, counts pooled over the pair's deliveries.
    A step is left out unless every delivery has a settled count for it."""
    events = sorted({o.event for o in pack.outcomes if o.stage == "funnel" and o.delivery_id in delivery_ids})
    out = []
    for ev in events:
        total = 0
        for did in delivery_ids:
            rep = _latest([o for o in pack.outcomes if o.delivery_id == did],
                          lambda o, ev=ev: o.event == ev and o.stage == "funnel")
            if rep is None or rep.count is None:
                total = None
                break
            total += rep.count
        if total:
            out.append({"funnel_event": ev, "funnel_count": total,
                        "outcome_share_pct": r2(100.0 * outcomes / total)})
    return out


def _placement(pack: EvidencePack, p) -> dict:
    req = pack.request
    d: dict = {}
    if p.outcomes is not None and p.spend_usd > 0:
        d["outcomes_per_100_usd"] = r2(100.0 * p.outcomes / p.spend_usd)
        if req.objective == "cost_per_outcome" and p.outcomes >= 2:
            d["cost_per_outcome_if_one_outcome_reversed"] = r2(p.spend_usd / (p.outcomes - 1))
        if req.objective == "net_value" and p.primary.value is not None:
            value, _ = _unit_value(pack, p.ad_id)
            if value is not None:
                per = value - (req.incentive_cost_usd or 0.0)
                d["net_value_per_usd"] = r2(p.primary.value / p.spend_usd)
                d["value_at_stake_per_reversed_outcome"] = r2(per)
                d["net_value_if_one_outcome_reversed"] = r2(p.primary.value - per)
        shares = _funnel_shares(pack, p.delivery_ids, p.outcomes)
        if shares:
            d["funnel_shares"] = shares
    s = p.secondary
    if s.status == "confirmed" and s.numerator is not None and s.denominator:
        raw = 100.0 * s.numerator / s.denominator
        sec = {"rate_with_one_more_event_pct": r2(100.0 * (s.numerator + 1) / s.denominator),
               "margin_to_limit_pp": r2(s.limit - raw if s.operator == "<=" else raw - s.limit)}
        if s.operator == "<=":
            sec["max_additional_events_within_limit"] = math.floor(s.limit * s.denominator / 100.0 + EPS) - s.numerator
        d["secondary"] = sec
    return d


def derived_facts(pack: EvidencePack, metrics: MetricsResult) -> dict:
    """{"placements": [...], "video_segments": [...]}: only entries with at least one number."""
    places = []
    for p in metrics.pairs:
        d = _placement(pack, p)
        if d:
            places.append({"ad_id": p.ad_id, "scope_id": p.scope_id, **d})
    segs = [{"segment_id": v.segment_report_id,
             "cta_clicks_per_100_playbacks": r2(100.0 * v.cta_clicks / v.playbacks_at_start)}
            for v in pack.video_segments if v.cta_clicks is not None and v.playbacks_at_start]
    return {"placements": places, "video_segments": segs}
