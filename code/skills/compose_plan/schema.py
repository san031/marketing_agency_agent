"""Composition: the text the model writes for one output row.

Same structured-output rules as the Parser's Intent (PLAN.md §1): every field
required, Optional for nullable values, no defaults, no free-form dicts. The
model writes text only; Python owns every number and every ID (skill.py checks
each one, and adds the test cost fields itself).
"""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewCreative(_Strict):
    scene: str = Field(description="What the new creative shows, opening first.")
    copy_text: str = Field(description="The words of the new copy, claims only the brief or the ad supports.")
    cta: str = Field(description="The call to action.")


class CreativeRec(_Strict):
    ad_variant_id: Optional[str] = Field(description="A campaign ad from the ads list; null for a new idea with no base ad.")
    element: str = Field(description="The part of the ad to change or keep, e.g. 'video opening', 'second sentence of the copy'.")
    proposed_change: str = Field(description="What to do, in one or two sentences.")
    reference_kind: Literal["video_segment", "copy_line", "image_detail", "none"]
    segment_id: Optional[str] = Field(description="video_segment only: the segment_id from video_segments that the change rests on.")
    copy_line: Optional[str] = Field(description="copy_line only: the exact words from that ad's copy.")
    image_detail: Optional[str] = Field(description="image_detail only: one of that ad's image details, copied exactly.")
    new_creative: Optional[NewCreative] = Field(description="A new creative (a new ad, or a new version written from scratch): its scene, copy and CTA. null for a change to one element of an existing ad.")
    reason: Optional[str] = Field(description="Why, citing the evidence; null if the change explains itself.")


class ProposedTest(_Strict):
    arms: list[str] = Field(description="Short names for the versions compared, current version first.")
    varied: list[str] = Field(description="What differs between the arms.")
    held_fixed: list[str] = Field(description="What stays the same, e.g. audience, offer, placement, spend per arm.")
    decision_rule: str = Field(description="The primary and secondary results that would make the client switch.")


class Finding(_Strict):
    comparison_id: str = Field(description="A comparison_id from completed_tests.")
    finding: str = Field(description="What the completed test showed, per arm, using only the numbers given.")


class Ref(_Strict):
    source_id: str = Field(description="A record ID that appears in the input.")
    detail: str = Field(description="The claim that record supports.")


class Composition(_Strict):
    rationale: str = Field(description="Two to four plain sentences: the decision, why, and what would change it.")
    creative_recommendations: list[CreativeRec]
    proposed_tests: list[ProposedTest]
    findings: list[Finding]
    extra_refs: list[Ref]
