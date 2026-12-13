"""What the Creative Inspector model returns for one video or one image.

Same structured-output rules as the other stages: every field required,
Optional for nullable values, no defaults, no free-form dicts.
"""
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FrameTag(_Strict):
    frame: int = Field(description="The frame number given with the image (1, 2, ...).")
    shown: str = Field(description="One sentence: what a viewer sees in this frame (people, product, setting, action).")
    on_screen_text: Optional[str] = Field(description="Text visible in the frame, word for word; null if none.")


class VideoTags(_Strict):
    frames: list[FrameTag]


class ImageTags(_Strict):
    details: list[str] = Field(description="Three to six short visible details a buyer could cite: product, count of items, people, setting, layout.")
    on_image_text: Optional[str] = Field(description="Text printed on the image, word for word; null if none.")
