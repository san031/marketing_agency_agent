"""Evidence skill: gather the case's records as of its cutoff.

Python only. It delegates the reading and the as_of cut to the data store
and records a summary in the trace.
"""
from __future__ import annotations

from core.contracts import EvidencePack, Request
from core.trace import CaseTrace
from data.store import DataStore
from skills.evidence import booking_terms, question_caps


def run(req: Request, store: DataStore, trace: CaseTrace) -> EvidencePack:
    with trace.stage("evidence") as st:
        pack = store.evidence_for(req)
        pack.shared_caps = question_caps.read(req, trace)
        pack.bookings = booking_terms.read_bookings(pack, trace)
        pack.unit_values = booking_terms.read_unit_values(pack, trace)
        eligible = [s.scope_id for s in pack.scopes if s.eligible == 1]
        ineligible = [s.scope_id for s in pack.scopes if s.eligible != 1]
        st["summary"] = {
            "brief": pack.brief.path if pack.brief else None,
            "scopes": len(pack.scopes),
            "eligible_scopes": eligible,
            "ineligible_scopes": ineligible,
            "deliveries": len(pack.deliveries),
            "outcome_reports": len(pack.outcomes),
            "secondary_reports": len(pack.secondaries),
            "ad_limits": [lim.limit_id for lim in pack.limits],
            "shared_caps": [c.ad_ids for c in pack.shared_caps],
            "bookings": [f"{b.kind}:{b.ad_id}@{b.scope_id}=${b.price_usd:g}" for b in pack.bookings],
            "unit_values": {u.ad_id: u.value_usd for u in pack.unit_values},
            "ab_comparisons": sorted({a.comparison_id for a in pack.ab_arms}),
            "video_segments": len(pack.video_segments),
            "peer_ads": [a.ad_id for a in pack.peer_ads],
            "excluded": len(pack.excluded),
        }
        if pack.brief is None:
            trace.issue("brief_missing", f"no brief found for {req.campaign_id}")
        for s in pack.scopes:
            if s.eligible != 1:
                trace.decide("scope_ineligible", f"{s.scope_id} ({s.region}, {s.audience}, {s.age_band}) is not eligible", scope_id=s.scope_id)
        for ex in pack.excluded:
            trace.decide(ex.reason_code, ex.detail, source_id=ex.source_id)
    return pack
