"""Creative Inspector: what a viewer sees in each campaign ad's video or image.

Run once (run.py, PAID: [stages.inspect], gpt-6.3-astra), saved to tags.json,
which is tracked in git. The pipeline only reads tags.json; it never calls a
vision model (PLAN.md §3 v1.2; RULES.md #18–19).

Videos: the models take no video, so one frame is cut (ffmpeg, from the
imageio-ffmpeg package) at the midpoint of each time window that the video
segment reports cover. The Composer cites segments, so these are the only
times it can cite. Images are sent as they are.

Python checks: a frame number must be one that was sent (others are dropped);
text is kept as the model read it and labelled as read by the model.
"""
from __future__ import annotations

import base64
import json
import subprocess
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from core.contracts import EvidencePack

SKILL_DIR = Path(__file__).resolve().parent
TAGS_PATH = SKILL_DIR / "tags.json"
INSTRUCTIONS = (SKILL_DIR / "instructions.md").read_text(encoding="utf-8")
CACHE_KEY = "inspect-v1"
FRAME_WIDTH = 768   # px; enough to read on-screen text, small enough to keep image tokens low


def ms_text(ms: int) -> str:
    """3000 -> '00:03', 7800 -> '00:07.8'."""
    s = ms / 1000
    whole = int(s)
    frac = f"{s - whole:.3f}".rstrip("0").rstrip(".")[1:]
    return f"{whole // 60:02d}:{whole % 60:02d}{frac}"


# ---------------------------------------------------------------- what to inspect

def media_plan(store) -> dict[str, dict]:
    """Every campaign ad's media: {media_path: {kind, files, ad_ids, windows[(start_ms, end_ms)]}}.

    Some image ads list several images in media_path, one per line (a carousel);
    they are one entry, keyed by the whole media_path, with every image in files."""
    plan: dict[str, dict] = {}
    ad_media = {a.ad_id: a.media_path for a in store.ads.values() if a.ad_source == "campaign" and a.media_path}
    for ad_id, path in sorted(ad_media.items()):
        files = [f.strip() for f in path.splitlines() if f.strip()]
        kind = "video" if len(files) == 1 and files[0].lower().endswith((".mp4", ".mov", ".webm")) else "image"
        plan.setdefault(path, {"kind": kind, "files": files, "ad_ids": [], "windows": set()})["ad_ids"].append(ad_id)
    dl_ad = {d.delivery_id: d.ad_id for d in store.deliveries}
    for v in store.segments:
        path = ad_media.get(dl_ad.get(v.delivery_id))
        if path and plan[path]["kind"] == "video":
            plan[path]["windows"].add((v.segment_start_ms, v.segment_end_ms))
    for p in plan.values():
        p["windows"] = sorted(p["windows"])
    return plan


def frame_jpeg(video: Path, at_ms: int) -> bytes:
    """One frame at at_ms as JPEG bytes, scaled to at most FRAME_WIDTH wide."""
    import imageio_ffmpeg   # only the one-time run needs it
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-ss", f"{at_ms / 1000:.3f}", "-i", str(video),
           "-frames:v", "1", "-vf", f"scale='min({FRAME_WIDTH},iw)':-2", "-q:v", "3",
           "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    if not out:
        raise RuntimeError(f"no frame at {at_ms} ms in {video.name}")
    return out


def _data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


def video_input(video: Path, windows: list[tuple[int, int]]) -> tuple[list, list[int]]:
    """Responses API input for one video: a label and an image per frame."""
    parts, times = [{"type": "input_text", "text": f"Video ad, {len(windows)} frames."}], []
    for i, (start, end) in enumerate(windows, 1):
        t = (start + end) // 2
        times.append(t)
        parts.append({"type": "input_text", "text": f"Frame {i} at {ms_text(t)}:"})
        parts.append({"type": "input_image", "image_url": _data_url(frame_jpeg(video, t))})
    return [{"role": "user", "content": parts}], times


def image_input(images: list[Path]) -> list:
    """One still image, or a carousel of several sent together in order."""
    if len(images) == 1:
        parts = [{"type": "input_text", "text": "Still image ad."},
                 {"type": "input_image", "image_url": _data_url(images[0].read_bytes())}]
    else:
        parts = [{"type": "input_text", "text": f"Carousel image ad, {len(images)} images in order."}]
        for i, image in enumerate(images, 1):
            parts.append({"type": "input_text", "text": f"Image {i}:"})
            parts.append({"type": "input_image", "image_url": _data_url(image.read_bytes())})
    return [{"role": "user", "content": parts}]


def check_video(tags, windows: list[tuple[int, int]], times: list[int]) -> tuple[list[dict], list[str]]:
    frames, issues, seen = [], [], set()
    for f in tags.frames:
        if not 1 <= f.frame <= len(windows) or f.frame in seen:
            issues.append(f"frame {f.frame} was not sent (or repeated); dropped")
            continue
        seen.add(f.frame)
        start, end = windows[f.frame - 1]
        frames.append({"start_ms": start, "end_ms": end, "frame_ms": times[f.frame - 1],
                       "shown": f.shown.strip(), "on_screen_text": (f.on_screen_text or "").strip() or None})
    missing = sorted(set(range(1, len(windows) + 1)) - seen)
    if missing:
        issues.append(f"no tag for frames {missing}")
    return sorted(frames, key=lambda x: x["start_ms"]), issues


# ---------------------------------------------------------------- lookup for the Composer

@lru_cache(maxsize=1)
def _load(path: str) -> dict:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8"))["media"] if p.exists() else {}


def tags_for(pack: EvidencePack, path: Path = TAGS_PATH) -> dict:
    """The saved tags for this case's campaign ads, keyed the way the Composer cites:
    {"segments": {segment_id: {...}}, "images": {ad_id: {...}}}. Empty if none saved."""
    media = _load(str(path))
    if not media:
        return {"segments": {}, "images": {}}
    out: dict = {"segments": {}, "images": {}}
    ads = {a.ad_id: a for a in pack.ads}
    by_window: dict[str, dict] = defaultdict(dict)
    for mpath, m in media.items():
        for f in m.get("frames", []):
            by_window[mpath][(f["start_ms"], f["end_ms"])] = f
    dl_ad = {d.delivery_id: d.ad_id for d in pack.deliveries}
    for v in pack.video_segments:
        ad = ads.get(dl_ad.get(v.delivery_id))
        f = by_window.get(ad.media_path, {}).get((v.segment_start_ms, v.segment_end_ms)) if ad else None
        if f:
            out["segments"][v.segment_report_id] = {"shown": f["shown"], "on_screen_text": f["on_screen_text"]}
    for ad in pack.ads:
        m = media.get(ad.media_path)
        if m and m.get("kind") == "image":
            out["images"][ad.ad_id] = {"details": m["details"], "on_image_text": m["on_image_text"]}
    return out
