"""Typed contracts passed between pipeline stages.

Every stage takes and returns these models, so a stage can be replaced
without touching the others. Records keep their dataset IDs so that every
number in the output can be traced back to the rows it came from.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

# --------------------------------------------------------------------------
# Raw records (one model per dataset table)
# --------------------------------------------------------------------------


class Request(BaseModel):
    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: Optional[date] = None
    budget_usd: float
    objective: Literal["cost_per_outcome", "max_confirmed_outcomes", "net_value"]
    success_event: str
    outcome_value_usd: Optional[float] = None
    incentive_cost_usd: Optional[float] = None
    secondary_metric: str
    secondary_operator: Literal["<=", ">="]
    secondary_limit_pct: float


class Brief(BaseModel):
    campaign_id: str
    path: str
    text: str


class Scope(BaseModel):
    scope_id: str
    case_id: Optional[str] = None
    country: str
    region: Optional[str] = None
    audience: str
    platform: str
    channel: str
    device: Optional[str] = None
    os: Optional[str] = None
    language: Optional[str] = None
    age_band: Optional[str] = None
    eligible: Optional[int] = None
    max_spend_usd: Optional[float] = None


class Ad(BaseModel):
    ad_id: str
    campaign_id: str
    ad_copy: Optional[str] = None
    cta: Optional[str] = None
    media_path: str = ""
    ad_source: Literal["campaign", "peer"]
    brand: str


class Delivery(BaseModel):
    delivery_id: str
    scope_id: str
    delivery_date: date
    impressions: int
    clicks: int
    interactions: Optional[int] = None
    video_starts: Optional[int] = None
    spend_usd: float
    ad_id: str


class OutcomeReport(BaseModel):
    report_id: str
    delivery_id: str
    event: str
    stage: Literal["funnel", "outcome"]
    count: Optional[int] = None
    reported_on: date
    settles_on: Optional[date] = None
    measurement_definition: Optional[str] = None


class SecondaryReport(BaseModel):
    report_id: str
    delivery_id: str
    metric: str
    numerator: Optional[int] = None
    denominator: Optional[int] = None
    window_days: int
    reported_on: date
    settles_on: Optional[date] = None


class AdLimit(BaseModel):
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: Optional[float] = None
    remaining_capacity: Optional[int] = None
    effective_on: date
    reported_on: date
    reason: str


class SharedCap(BaseModel):
    """A spending cap shared by several ads, stated in the request's question (RULES.md #31a)."""

    ad_ids: list[str]
    cap_usd: float
    effective_on: date
    quote: str  # the question's sentences it was read from


class Booking(BaseModel):
    """A whole booking signed in an ad limit's reason text (PLAN.md §3 step 5).

    block: book at most one, at exactly price_usd; rank by projected outcomes.
    reservation: one full-budget alternative valued at contribution_usd per order;
    fund only if its projected net value is positive.
    """

    kind: Literal["block", "reservation"]
    ad_id: str
    scope_id: str
    limit_id: str
    price_usd: float
    contribution_usd: Optional[float] = None
    quote: str


class UnitValue(BaseModel):
    """A per-ad contribution per qualifying outcome stated in the question."""

    ad_id: str
    value_usd: float
    effective_on: date
    quote: str


class AbArm(BaseModel):
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: date


class VideoSegment(BaseModel):
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int
    reported_on: date


# --------------------------------------------------------------------------
# Stage outputs
# --------------------------------------------------------------------------


class Exclusion(BaseModel):
    """A record that exists but was not used, and why."""

    source_id: str
    reason_code: str
    detail: str


class EvidencePack(BaseModel):
    """Everything the case may use, already cut at as_of."""

    request: Request
    brief: Optional[Brief] = None
    scopes: list[Scope] = Field(default_factory=list)
    ads: list[Ad] = Field(default_factory=list)
    deliveries: list[Delivery] = Field(default_factory=list)
    outcomes: list[OutcomeReport] = Field(default_factory=list)
    secondaries: list[SecondaryReport] = Field(default_factory=list)
    limits: list[AdLimit] = Field(default_factory=list)
    shared_caps: list[SharedCap] = Field(default_factory=list)  # from the question, in force at as_of
    bookings: list[Booking] = Field(default_factory=list)  # from the ad limits in force
    unit_values: list[UnitValue] = Field(default_factory=list)  # from the question, in force at as_of
    ab_arms: list[AbArm] = Field(default_factory=list)
    video_segments: list[VideoSegment] = Field(default_factory=list)
    peer_ads: list[Ad] = Field(default_factory=list)
    peer_deliveries: list[Delivery] = Field(default_factory=list)
    excluded: list[Exclusion] = Field(default_factory=list)


Status = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


class Metric(BaseModel):
    name: str
    value: Optional[float] = None
    unit: str
    status: Status
    formula: str = ""
    source_ids: list[str] = Field(default_factory=list)
    settles_on: Optional[date] = None


class SecondaryMetric(Metric):
    operator: str
    limit: float
    meets_limit: Optional[bool] = None
    numerator: Optional[int] = None
    denominator: Optional[int] = None


class PairMetrics(BaseModel):
    """Metrics for one ad in one scope (its deliveries pooled)."""

    ad_id: str
    scope_id: str
    delivery_ids: list[str]
    spend_usd: float
    outcomes: Optional[int] = None
    primary: Metric
    secondary: SecondaryMetric
    rank_score: Optional[float] = None  # higher is better
    fundable: bool = False
    reasons: list[str] = Field(default_factory=list)


class AllocationLine(BaseModel):
    ad_id: str
    scope_id: str
    amount_usd: float
    binding: str  # which constraint stopped this line from getting more
    source_ids: list[str] = Field(default_factory=list)


class MetricsResult(BaseModel):
    pairs: list[PairMetrics] = Field(default_factory=list)
    min_confirmed_outcomes: Optional[int] = None  # from the Intent (v1.1), for the rationale


class AllocationResult(BaseModel):
    lines: list[AllocationLine] = Field(default_factory=list)
    unallocated_usd: float
    notes: list[str] = Field(default_factory=list)
    booking_notes: list[str] = Field(default_factory=list)  # one line per booking considered, for the rationale
    closed_notes: list[str] = Field(default_factory=list)  # closures read from the question (v1.1), for the rationale


class ValidationIssue(BaseModel):
    code: str
    detail: str


class CaseResult(BaseModel):
    """One output.csv row, before serialisation."""

    case_id: str
    allocations: list[dict]
    unallocated_budget_usd: float
    decision_metrics: list[dict]
    creative_recommendations: list[dict] = Field(default_factory=list)
    comparisons: list[dict] = Field(default_factory=list)
    evidence_refs: list[dict] = Field(default_factory=list)
    rationale: str = ""
