"""Offline checks of the Creative Inspector ($0, no model calls).

Run:  python code/tests/test_creative_inspect.py

  * media plan: 28 campaign videos with 127 segment windows, 38 campaign images
    (3 of them carousels of 3, 3 and 8 images; every listed file exists)
  * a frame is cut as a JPEG (needs imageio-ffmpeg; skipped with a note if missing)
  * check_video keeps frames that were sent and drops others
  * tags_for maps saved frames to the case's segment IDs and images to ad IDs
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from core.trace import CaseTrace  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402
from skills.creative_inspect import skill as ci  # noqa: E402
from skills.creative_inspect.schema import FrameTag, VideoTags  # noqa: E402
from skills.evidence import skill as evidence  # noqa: E402


def main() -> int:
    store = DataStore()
    plan = ci.media_plan(store)
    videos = {p: m for p, m in plan.items() if m["kind"] == "video"}
    images = {p: m for p, m in plan.items() if m["kind"] == "image"}
    assert len(videos) == 28 and sum(len(m["windows"]) for m in videos.values()) == 127, len(videos)
    assert len(images) == 38, len(images)
    carousels = {p: m for p, m in images.items() if len(m["files"]) > 1}
    assert sorted(len(m["files"]) for m in carousels.values()) == [3, 3, 8], carousels.keys()
    assert all((store.dir / f).exists() for m in plan.values() for f in m["files"])
    two = ci.image_input([store.dir / f for f in next(iter(carousels.values()))["files"][:2]])
    assert [x["type"] for x in two[0]["content"]] == ["input_text", "input_text", "input_image",
                                                      "input_text", "input_image"]

    note = ""
    try:
        import imageio_ffmpeg  # noqa: F401
        path = next(iter(videos))
        jpeg = ci.frame_jpeg(store.dir / path, videos[path]["windows"][0][0] + 100)
        assert jpeg[:2] == b"\xff\xd8", "not a JPEG"
    except ImportError:
        note = " (frame cut skipped: imageio-ffmpeg not installed)"

    windows = [(0, 3000), (3000, 4000)]
    frames, issues = ci.check_video(VideoTags(frames=[
        FrameTag(frame=1, shown="A phone.", on_screen_text="Order ahead"),
        FrameTag(frame=3, shown="x", on_screen_text=None)]), windows, [1500, 3500])
    assert [f["start_ms"] for f in frames] == [0] and frames[0]["on_screen_text"] == "Order ahead"
    assert any("frame 3" in i for i in issues) and any("[2]" in i for i in issues), issues

    # tags_for on case_01 with a temporary tags file
    req = {r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "sample_marketing_requests.csv")}["case_01"]
    pack = evidence.run(req, store, CaseTrace("case_01"))
    ad13 = next(a for a in pack.ads if a.ad_id == "ad_13")
    seg = next(v for v in pack.video_segments if v.segment_report_id == "video-segment_02")
    doc = {"media": {ad13.media_path: {"kind": "video", "ad_ids": ["ad_13"], "frames": [
        {"start_ms": seg.segment_start_ms, "end_ms": seg.segment_end_ms, "frame_ms": 0,
         "shown": "A phone shows the app.", "on_screen_text": "Order ahead in the app."}]}}}
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "tags.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        got = ci.tags_for(pack, p)
    assert got["segments"]["video-segment_02"]["on_screen_text"] == "Order ahead in the app.", got
    assert ci.ms_text(7800) == "00:07.8"

    print(f"PASS: media plan (28 videos, 127 frames, 38 images incl. 3 carousels), frame cut, check_video, tags_for{note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
