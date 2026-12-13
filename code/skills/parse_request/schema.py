"""Intent: what a request's question text adds to the structured fields.

Structured-output rules (PLAN.md §1): every field required, Optional for
nullable values, no defaults, no free-form dicts. Field descriptions reach the
model through text_format; the rules themselves are in instructions.md.
skill.py checks the result in Python: each quote is in the question, every ID
and region is in the case's lists, and every date parses.
"""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Closure(_Strict):
    quote: str = Field(description="The question's words saying it is closed, word for word.")
    region: Optional[str] = Field(description="Closed region as in the scope list, only if the whole market is closed.")
    scope_ids: list[str] = Field(description="Every scope in that closed region, eligible or not; [] for a narrower closure.")
    ad_ids: list[str] = Field(description="Ads the closure names, from the ad list; [] if none.")


class TestPricing(_Strict):
    quote: str
    media_per_arm_usd: Optional[float] = Field(description="Per-arm amount the question says a test costs or can be reserved at.")
    min_media_per_arm_usd: Optional[float] = Field(description="Per-arm amount the question says is required, a minimum, or 'at least'.")
    one_time_fees_usd: list[float] = Field(description="One-time fees, e.g. setup or production.")
    arms: Optional[int] = Field(description="Number of arms if stated.")
    price_in_missing_source: bool = Field(description="True if the question points to a quote, sheet or timeline whose numbers it does not give.")


class ResultDeadline(_Strict):
    quote: str
    date: Optional[str] = Field(description="YYYY-MM-DD; year from as_of if not given.")


class Condition(_Strict):
    quote: str
    kind: Literal["min_confirmed_outcomes", "test_only_if", "secondary_definition",
                  "spend_instruction", "other"]
    ad_ids: list[str]
    number: Optional[float]


Ask = Literal[
    "allocate", "explain_exclusion", "spare_room",
    "rate_with_one_more_event", "max_tolerable_events", "pp_gap_to_limit",
    "outcomes_per_100_usd", "net_value_per_usd", "cost_if_one_outcome_reversed",
    "funnel_to_outcome_share", "cta_clicks_per_100_playbacks",
    "analyze_completed_test", "propose_test", "test_cost_and_timing",
    "cite_copy", "cite_timestamp", "cite_image", "new_creative_brief", "peer_benchmark",
]


class Intent(_Strict):
    summary: str = Field(description="One sentence: what the client wants decided.")
    markets_to_book: list[str] = Field(description="Regions the question names and asks to book, fund, allocate, commit, reserve or fill (or a plain word for placing money, such as buy or split), written as in the scope list; [] if none is named.")
    closures: list[Closure]
    min_confirmed_outcomes: Optional[int]
    test_pricing: Optional[TestPricing]
    result_deadline: Optional[ResultDeadline]
    conditions: list[Condition]
    asks: list[Ask]
    missing_evidence: list[str] = Field(description="The question's words for anything it relies on that is not provided.")


CHECKED_FIELDS = ("markets_to_book", "closures", "min_confirmed_outcomes",
                  "test_pricing", "result_deadline")   # test_intent.py fails on these
SHOWN_FIELDS = ("asks", "conditions", "summary", "missing_evidence")  # printed, never failed on
