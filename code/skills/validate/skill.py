"""Validator skill: hard checks on a finished row before it is written.

Python only. It never changes the row. It reports issues in the trace; from
v1.1 the pipeline uses them to retry the failing stage once.
"""
from __future__ import annotations

from collections import defaultdict

from core.contracts import CaseResult, EvidencePack, MetricsResult, ValidationIssue
from core.trace import CaseTrace
from skills.metrics_allocation.skill import _limit_dollars, _limit_in_force

TOL = 0.01


def validate(row: CaseResult, pack: EvidencePack, metrics: MetricsResult, trace: CaseTrace) -> list[ValidationIssue]:
    with trace.stage("validate") as st:
        issues: list[ValidationIssue] = []
        req = pack.request
        scopes = {s.scope_id: s for s in pack.scopes}
        campaign_ads = {a.ad_id for a in pack.ads}
        pair = {(p.ad_id, p.scope_id): p for p in metrics.pairs}

        total = 0.0
        per_scope = defaultdict(float)
        for a in row.allocations:
            ad, sid, amt = a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"])
            total += amt
            per_scope[sid] += amt
            if amt <= 0:
                issues.append(ValidationIssue(code="non_positive_allocation", detail=f"{ad}@{sid} {amt}"))
            if sid not in scopes:
                issues.append(ValidationIssue(code="scope_not_in_case", detail=sid))
                continue
            if scopes[sid].eligible != 1:
                issues.append(ValidationIssue(code="scope_ineligible", detail=sid))
            if ad not in campaign_ads:
                issues.append(ValidationIssue(code="ad_not_campaign_ad", detail=ad))
            p = pair.get((ad, sid))
            if p is None or not p.fundable:
                issues.append(ValidationIssue(code="pair_not_fundable", detail=f"{ad}@{sid}"))
        for a in row.allocations:
            ad, sid, amt = a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"])
            p = pair.get((ad, sid))
            lim = _limit_in_force(pack, ad, sid)
            lim_room = _limit_dollars(lim, p) if (lim and p) else None
            if lim_room is not None and amt > lim_room + TOL:
                issues.append(ValidationIssue(code="ad_limit_exceeded", detail=f"{ad}@{sid}: {amt} > {lim_room:.2f}"))
        for c in pack.shared_caps:
            spent = sum(float(a["allocation_usd"]) for a in row.allocations if a["ad_variant_id"] in c.ad_ids)
            if spent > c.cap_usd + TOL:
                issues.append(ValidationIssue(code="shared_cap_exceeded",
                                              detail=f"{'+'.join(c.ad_ids)}: {spent} > {c.cap_usd}"))
        for sid, amt in per_scope.items():
            cap = scopes[sid].max_spend_usd if sid in scopes else None
            if cap is not None and amt > cap + TOL:
                issues.append(ValidationIssue(code="scope_cap_exceeded", detail=f"{sid}: {amt} > {cap}"))
        if abs(total + float(row.unallocated_budget_usd) - req.budget_usd) > TOL:
            issues.append(ValidationIssue(code="budget_not_reconciled",
                                          detail=f"{total} + {row.unallocated_budget_usd} != {req.budget_usd}"))
        if float(row.unallocated_budget_usd) < -TOL:
            issues.append(ValidationIssue(code="negative_unallocated", detail=str(row.unallocated_budget_usd)))
        for name in ("allocations", "decision_metrics", "creative_recommendations", "comparisons", "evidence_refs"):
            value = getattr(row, name)
            if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
                issues.append(ValidationIssue(code="json_not_array_of_objects", detail=name))

        for i in issues:
            trace.issue(i.code, i.detail)
        st["summary"] = {"issues": len(issues)}
    return issues
