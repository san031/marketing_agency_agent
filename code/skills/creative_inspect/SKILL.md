# creative_inspect: what a viewer sees in each ad

**What it does:** a vision model describes each campaign ad's creative once, so the Composer can cite a timestamp or an image detail (RULES.md #18–19). Videos: the models take no video, so `ffmpeg` (from `imageio-ffmpeg`) cuts one frame at the midpoint of each time window the video segment reports cover (28 videos, 127 frames). Images (38) are sent as they are.

**Stage:** `[stages.inspect]` in `code/config.toml` (gpt-6.3-astra, effort low, no escalation). Run once with `run.py` (PAID, user approval first); the pipeline only reads `tags.json` and never calls a vision model.

## Files
| File | Role |
|---|---|
| `instructions.md` | The model's prompt (rules 1–6). |
| `schema.py` | `VideoTags` (one `FrameTag` per frame: shown, on-screen text) and `ImageTags` (details, on-image text). |
| `skill.py` | `media_plan()`, `frame_jpeg()`, `video_input()` / `image_input()`, `check_video()`, and `tags_for(pack)` for the Composer. |
| `run.py` | The one-time run: saves after each file, resumes, `--limit` for a pilot, `--fresh` to redo. Usage per run is saved in the file. |
| `tags.json` | The saved tags (tracked in git; `.gitignore` exception). Text is as read by the model. |

## What Python checks
| Part | Check | If it fails |
|---|---|---|
| video frames | frame number is one that was sent, not repeated | dropped; listed in the file's `issues` |
| video frames | every frame sent has a tag | listed in `issues` |
| Composer: image detail | copied exactly from that ad's saved details | recommendation dropped (`compose_bad_reference`) |

On-screen text cannot be checked against the pixels; evidence refs label it as read by the Creative Inspector.

## Tests
- `code/tests/test_creative_inspect.py` (offline, $0): media plan counts, a frame cut as JPEG, `check_video`, `tags_for` on case_01.
- `code/tests/test_compose_check.py`: image-detail references.

## Not its job
Judging which creative works (the Composer, from the metrics), audio, or anything between the sampled frames.
