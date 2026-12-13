"""Caps written only in the question text, read in Python (RULES.md #31a).

The dataset states shared caps in one fixed wording:
  "The shared cap covers ad_135 and ad_136 together. The shared cap published
   and effective on 2026-09-29 was $133. The shared cap published and effective
   on 2026-10-05 is $110."
The cap in force is the latest one effective on or before as_of (as for ad
limits, rule 27). A question that mentions a shared cap this reader cannot
parse is reported, never ignored silently.
"""
from __future__ import annotations

import re
from datetime import date

from core.contracts import Request, SharedCap
from core.trace import CaseTrace

_COVERS = re.compile(r"The shared cap covers ((?:ad_\d+)(?:(?:, | and |, and )ad_\d+)+) together\.")
_VALUE = re.compile(r"The shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:is|was) \$([\d,]+(?:\.\d+)?)\.?")


def read(req: Request, trace: CaseTrace) -> list[SharedCap]:
    q = req.question
    if "shared cap" not in q.lower():
        return []
    covers = _COVERS.search(q)
    values = [(date.fromisoformat(d), float(v.replace(",", "")), m.group(0))
              for m in _VALUE.finditer(q) for d, v in [m.groups()]]
    if not covers or not values:
        trace.issue("shared_cap_unparsed", "question mentions a shared cap this reader cannot parse")
        return []
    ad_ids = re.findall(r"ad_\d+", covers.group(1))
    in_force = [v for v in values if v[0] <= req.as_of]
    if not in_force:
        trace.decide("shared_cap_not_yet_effective", f"shared cap on {ad_ids} not effective by {req.as_of}")
        return []
    eff, cap, quote = max(in_force)
    trace.decide("shared_cap", f"{' + '.join(ad_ids)} share ${cap:g} (effective {eff}, from the question)",
                 ad_ids=ad_ids, cap_usd=cap)
    return [SharedCap(ad_ids=ad_ids, cap_usd=cap, effective_on=eff, quote=f"{covers.group(0)} {quote}")]
