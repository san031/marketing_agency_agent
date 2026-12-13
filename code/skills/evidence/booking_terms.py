"""Booking and contribution terms written as text, read in Python (PLAN.md §3 step 5).

Three fixed wordings in the dataset move money but are not in a numeric column:

1. Ad-limit reason, single block (10 graded cases):
   "Signed indivisible booking for the next flight: $150 total, one market and ad.
    ... No partial placement."
   -> the ad can be booked only as one whole block at that price.
2. Ad-limit reason, signed finance terms (10 graded cases):
   "Signed account finance terms for this full $135 booking. Contribution is $9.20
    per qualifying order, after merchandise and fulfillment costs and before the
    per-order incentive."
   -> one full reservation at that price, valued at that contribution per order.
3. Question, per-ad contribution (6 graded cases):
   "The signed contribution terms published and effective on 2026-12-15 are $22 per
    qualifying unit for ad_09 and $25 for ad_11."
   -> the outcome value for each ad when the request has none.

Only the ad limit in force (latest reported and effective by as_of, RULES.md #27)
is read, so a superseded quote or a next-cycle revision is never used. A question
that names these terms but yields nothing here is caught by the validator
(`terms_unparsed`).
"""
from __future__ import annotations

import re
from datetime import date

from core.contracts import Booking, EvidencePack, UnitValue
from core.trace import CaseTrace

_BLOCK = re.compile(r"Signed indivisible booking[^$]*\$([\d,]+(?:\.\d+)?) total")
_TERMS = re.compile(r"Signed account finance terms for this full \$([\d,]+(?:\.\d+)?) booking\. "
                    r"Contribution is \$([\d,]+(?:\.\d+)?) per qualifying order")
_QTERMS = re.compile(r"The signed contribution terms published and effective on (\d{4}-\d{2}-\d{2}) are "
                     r"\$([\d,]+(?:\.\d+)?) per qualifying unit for (ad_\d+) and \$([\d,]+(?:\.\d+)?) for (ad_\d+)\.")


def _usd(s: str) -> float:
    return float(s.replace(",", ""))


def read_bookings(pack: EvidencePack, trace: CaseTrace) -> list[Booking]:
    """Bookings from the ad limit in force for each campaign ad in an eligible scope."""
    eligible = {s.scope_id for s in pack.scopes if s.eligible == 1}
    campaign_ads = {a.ad_id for a in pack.ads}
    latest: dict[tuple[str, str], object] = {}
    for lim in pack.limits:
        if lim.scope_id in eligible and lim.ad_id in campaign_ads:
            key = (lim.ad_id, lim.scope_id)
            if key not in latest or (lim.effective_on, lim.reported_on, lim.limit_id) > (
                    latest[key].effective_on, latest[key].reported_on, latest[key].limit_id):
                latest[key] = lim
    out: list[Booking] = []
    for (ad_id, scope_id), lim in sorted(latest.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if (m := _BLOCK.search(lim.reason)):
            b = Booking(kind="block", ad_id=ad_id, scope_id=scope_id, limit_id=lim.limit_id,
                        price_usd=_usd(m.group(1)), contribution_usd=None, quote=m.group(0))
        elif (m := _TERMS.search(lim.reason)):
            b = Booking(kind="reservation", ad_id=ad_id, scope_id=scope_id, limit_id=lim.limit_id,
                        price_usd=_usd(m.group(1)), contribution_usd=_usd(m.group(2)), quote=m.group(0))
        else:
            continue
        out.append(b)
        extra = f", contribution ${b.contribution_usd:g} per order" if b.contribution_usd is not None else ""
        trace.decide("booking_terms", f"{ad_id}@{scope_id}: whole {b.kind} at ${b.price_usd:g}{extra} "
                                      f"({lim.limit_id})", ad_id=ad_id, scope_id=scope_id, source_id=lim.limit_id)
    return out


def read_unit_values(pack: EvidencePack, trace: CaseTrace) -> list[UnitValue]:
    """Per-ad contribution stated in the question; the latest effective by as_of applies."""
    req = pack.request
    found: dict[str, UnitValue] = {}
    for m in _QTERMS.finditer(req.question):
        eff = date.fromisoformat(m.group(1))
        if eff > req.as_of:
            trace.decide("unit_value_not_yet_effective", f"contribution terms effective {eff} are after as_of")
            continue
        for ad_id, v in ((m.group(3), m.group(2)), (m.group(5), m.group(4))):
            if ad_id not in found or eff > found[ad_id].effective_on:
                found[ad_id] = UnitValue(ad_id=ad_id, value_usd=_usd(v), effective_on=eff, quote=m.group(0))
    for u in found.values():
        trace.decide("unit_value", f"{u.ad_id}: ${u.value_usd:g} per qualifying unit (effective {u.effective_on}, "
                                   f"from the question)", ad_id=u.ad_id)
    return sorted(found.values(), key=lambda u: u.ad_id)
