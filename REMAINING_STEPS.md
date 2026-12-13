# Remaining steps: what is left, and what breaks if it is skipped

State as of 2026-12-13, after PLAN.md §3 step 5 (first part). Written so any agent can pick up at any step. **PLAN.md** holds the plan and decisions, **RULES.md** the business rules and their guards, **SUMMARY_v1.1.md** the full hand-off (architecture, file-by-file details, known bugs). This file is the to-do list with the cost of not doing each item.

## Before you start any step

1. Read `PLAN.md`, `RULES.md`, this file and **`COMPROMISES.md`** (what was cut, and which later steps it sets back; search it for your step number before starting). `CLAUDE.md` loads only `AGENTS.md` and `RULES.md`. If you cut or shorten anything, add a row to `COMPROMISES.md` in the same turn.
2. Run the session-start check in `SUMMARY_v1.1.md` §9 (files were reverted on disk twice without a command), then run all tests:
   ```sh
   cd c:/testing/hackathons/hackerrank-orchestrate-december26
   export PYTHONIOENCODING=utf-8
   .venv/Scripts/python.exe code/tests/test_samples.py | tail -1        # 37/37
   .venv/Scripts/python.exe code/tests/test_store_asof.py | tail -1     # PASS
   .venv/Scripts/python.exe code/tests/test_booking_terms.py            # PASS
   .venv/Scripts/python.exe code/tests/test_output_csv.py | tail -1     # OK
   ```
3. Append a `SESSION START` entry to `log.txt`, then one entry per user turn (format in `AGENTS.md`).
4. Working rules from the user: show each file or diff **before** writing it; ask instead of assuming; count coverage, don't assume it; never open or print `.env`; get approval before any paid model run.
5. Each step below says how to tell whether it is already done. Check that first, then continue from the first step that isn't.

## Legend

- **Required**: the submission is incomplete or invalid without it (`SUBMISSION.md`, `problem_statement.md`).
- **Score**: affects the quality of `output.csv` or the evaluator's verdicts, not validity.
- **Optional**: v1.3–v1.7 roadmap; each keeps the project submittable.

## Summary

| No. | Step | Version | Type | Cost | Needs user | Time box |
|---|---|---|---|---|---|---|
| 5 | Template review (rest) | v1.1 | Score | $0 | Confirm tags | 15 min |
| 6 | Parser rules, generalized | v1.1 | Score | $0 | Approve rule texts | 20 min |
| 7 | Answer key + `test_intent.py` | v1.1 | Score (v1.1 pass check) | $0 | Review entries | 20 min |
| 8 | First paid Parser run | v1.1 | Score | ~$0.10 | Approve spend | 15 min |
| 9 | Apply the Intent in the pipeline | v1.1 | Score | $0 | See diff | 15 min |
| 10 | `calculations.py` (test cost and timing only) | v1.1 | Score | $0 | See diff | 10 min |
| 11 | Model Composer | v1.1 | Score | ~$0.05 tests | See diff | 30 min |
| 12 | Runner (flags, usage in manifest) | v1.1 | **Required** (usage report needs it) | $0 | See diff | 15 min |
| 13 | Full run on 500 cases | v1.1 | **Required** (`output.csv` from a real run) | ~$1–2 | Approve spend | 20 min |
| 14 | Creative Inspector | v1.2 | Score | ~$1–3 | Approve spend | 40 min |
| 15 | Evaluator | v1.2 | **Required** | $0 | See diff | 35 min |
| 16 | Usage report | v1.2 | **Required** | $0 | — | 10 min |
| 17 | Solution README | v1.2 | **Required** | $0 | Review | 15 min |
| 18 | Packaging and upload | v1.2 | **Required** | $0 | User uploads | 30 min |
| 19–23 | v1.3–v1.7 | v1.3+ | Optional | varies | Yes | after submission |

Numbers 14–23 continue PLAN.md's numbering past step 13; PLAN.md lists them by version name.

**Minimum to submit** (if time runs out): steps 12, 13 (or a `--no-llm` run), 15, 16, 17, 18. Everything else improves the score.

---

## Step 5: Template review, remaining part (v1.1)

**Done so far:** tag table for the 71 repeated question patterns; readers for single blocks, signed reservations and question-stated contribution (`skills/evidence/booking_terms.py`, RULES #31b, `test_booking_terms.py`, `evaluation.md` section 4).

**Left:**
1. Pattern "Account note: Use the available room in each approved market where the delivery-level results support it." (34 graded cases). Decide whether it means "fill room in *every* approved market" rather than the current greedy fill (best pair first until the budget runs out). Check against the outputs of these 34 cases: does any approved market with a fundable pair get $0?
2. Pattern "Which existing ad can we fund under the placement review… Placement approval requires the shipped creative to use X." (20 cases). Check whether it should exclude ads whose creative lacks X (that would move money).
3. Recheck "Require at least N confirmed outcomes before funding an unproven option." (40 cases) on case_70 and case_74, where the better ad takes the whole uncapped scope.
4. Scan the other 214 `ad_limits.reason` templates for wording that moves money (as the block and finance-term wordings did). Script idea: group reasons with numbers replaced by `#`, list templates per graded case.

**How to tell if done:** PLAN.md step 5 shows ✅ and lists the outcome of items 1–4.

**Check:** 37/37; full-run diff changes only the cases the new readers explain; any new reader gets a validator check that reads the question.

**If skipped:**
- Items 1–2 may leave wrong allocations in up to 54 graded cases (34 + 20), with no warning, because nothing checks these readings.
- Item 3: if the minimum applies to the funded ad, case_70 and case_74 fund an ad the question says not to.
- Item 4: hidden constraints stay unread. The blocks and finance terms were found this way and changed 25 cases, so more may exist.

---

## Step 6: Parser rules, generalized (v1.1)

**What:** apply the three rule texts waiting for approval (full text in `SUMMARY_v1.1.md` §7 step 6) to `code/skills/parse_request/instructions.md`:
- rule 10 (markets to book: named with a booking verb; short forms; leave out blockers and background; `[]` if none named)
- rule 4 (list every scope in a closed region)
- rule 5 (required/minimum/at least → `min_media_per_arm_usd`; costs/reserve at → `media_per_arm_usd`)

Also decide whether `Intent` gets a `shared_caps` field as a second opinion to the Python reader.

**How to tell if done:** `instructions.md` rule 10 starts "Markets to book: a region goes in markets_to_book only if…".

**If skipped:** the Parser over-fits the cases it was drafted on. Markets named only as background get booked, and minimum per-arm amounts are read as costs. That gives wrong test prices in `comparisons_json` (RULES #16), and, once step 9 is in, possibly wrong closures. No direct effect on today's allocations, because the Parser isn't wired in yet.

---

## Step 7: Answer key and `test_intent.py` (v1.1)

**What:** `code/tests/gold_intents.json` for the 37 samples plus 8 graded cases (c121, c91, c88, c433, c55, c513, c209, c43). Every value must follow from a written rule (draft facts in `SUMMARY_v1.1.md` §7 step 7). Then `code/tests/test_intent.py`: it fails on `CHECKED_FIELDS` and shows `SHOWN_FIELDS`, and `--live` caches the model's Intents so reruns are free.

**How to tell if done:** both files exist and `test_intent.py` runs offline against a cache.

**If skipped:**
- The v1.1 pass check "the parsed intent is correct on the 37 samples" can't be shown.
- Parser mistakes reach allocations unnoticed after step 9, for example a false closure in c209 or c513, which must close nothing.
- Prompt changes can't be measured.

---

## Step 8: First paid Parser run (v1.1)

**What:** `test_intent.py --live` on gpt-6-luna for the 45 cases (about $0.10), at most one prompt fix and rerun. Count drops and repairs. Add retry-with-feedback only if there are more than 2.

**How to tell if done:** an Intent cache file exists for the 45 cases, and PLAN.md records the pass result.

**If skipped:** the Parser has never run for real. The first real call would happen inside the 500-case run (step 13), where a schema or prompt failure means 500 fallbacks and wasted spend. The SDK path that loses usage on a schema failure (SUMMARY §8.6) would also go unseen until then.

---

## Step 9: Apply the Intent in the pipeline (v1.1)

**What:** wire `skills/parse_request` into `core/pipeline.py` after evidence:
- a closed market becomes a $0 scope cap
- a closed dealer or ad becomes a $0 ad limit
- a minimum number of confirmed outcomes blocks funding

It's a safeguard: all 4 sample closures are already in the data. On model failure, the Intent is `None` and the case runs as today.

**How to tell if done:** `pipeline.py` calls `parse_request`, and traces show a `parse` stage.

**If skipped:**
- Conditions written only in the question are ignored (RULES #31): minimum outcomes in 40 graded cases, account notes, closures.
- Today this changes 0 allocations as counted, so the risk is mainly to the evaluator's reasoning checks and to any case step 5 finds.
- The Parser cost is spent for nothing if step 8 ran but this step didn't.

---

## Step 10: `calculations.py`, test cost and timing only (v1.1)

**What:** `code/skills/metrics_allocation/calculations.py` for RULES #16–17:
- `estimated_cost_usd` = both arms plus fees
- `available_for_test_usd` = budget left after the rollout
- `fits_budget`
- `fits_deadline`, allowing delivery plus reporting time

The inputs are the test prices and result date from the Intent. The other what-ifs move to v1.4.

**How to tell if done:** the file exists, and `comparisons_json` proposed tests carry these fields on cases with stated prices (c121, c91, c636, c637).

**If skipped:**
- Proposed tests miss the cost and timing fields that `dataset/output_json.md` and RULES #16–17 require when prices or a result date are given (14 cases with a per-arm minimum, 7 with a fee, 5 with a result date).
- The evaluator's "test design addresses cost and timing" check fails on those cases.
- If the model writes these numbers instead, they're unchecked arithmetic.

---

## Step 11: Model Composer (v1.1)

**What:** `code/skills/compose_plan/skill.py` on gpt-6-luna. It writes:
- creative recommendations
- proposed tests (arms, `decision_rule` on both metrics, RULES #15b)
- analyzed findings (per arm, RULES #15a)
- extra refs
- the rationale (RULES #14)

It's merged with the template's numbers. Ref IDs not in the evidence are dropped, and the template is the fallback.

**How to tell if done:** the file exists, and traces show `compose` `llm_calls` with token counts.

**If skipped:**
- `creative_recommendations_json` stays `[]` in all 500 rows.
- Rationale, findings and tests stay template text: no "what would change the plan" (RULES #14), no `decision_rule` (#15b), and no creative brief with scene, copy and CTA (#19).
- These are graded parts of each row, so expect lower reasoning and creative scores across most cases. Allocations are unaffected.

---

## Step 12: Runner (v1.1), required for the usage report

**What:** `code/main.py` with:
- ThreadPoolExecutor (concurrency from `config.toml`)
- `--no-llm`, `--cases`, `--limit`
- `UsageMeter.summary()` (per-model tokens and cost) in `run_manifest.json`
- `test_samples.py --llm`

**How to tell if done:** `python code/main.py --help` lists the flags, and the manifest has a `usage` block.

**Check:** `--no-llm` output is byte-identical to the current `output.csv`.

**If skipped:**
- There are no per-model token totals for the run that made `output.csv`, so `usage_report.md` (required) can't be produced from data.
- Without `--no-llm`, there's no free fallback run if spending must stop.
- 500 sequential model calls are slow.

---

## Step 13: Full run on 500 cases (v1.1), required

**What:** `python code/main.py` with the models on (~$1–2, hard cap `max_run_usd` $5 in `config.toml`). Get approval first.

**Done when:**
- 37/37
- `test_output_csv.py` OK
- 0 validator issues
- the 500-row diff against the `--no-llm` output changes only cases the Intent or Composer explains

**How to tell if done:** `run_manifest.json` shows models used and a non-zero cost, and PLAN.md records the result.

**If skipped:** `output.csv` comes from the no-model run only. That's still a real run and valid (RULES #38), but it carries all the drawbacks of steps 9–11. **Never hand-edit `output.csv`**: fix the code and rerun.

---

## Step 14: Creative Inspector (v1.2)

**What:** `code/skills/creative_inspect/`, which cuts videos in `dataset/media/` into frames with ffmpeg (no model takes video input) and tags them with timestamps on gpt-6.3-astra, called once per creative and cached. The tags feed the Composer, so it can cite the exact timestamp, image detail or line of copy (RULES #18–19).

**How to tell if done:** the folder exists and a tag cache is filled for the media used by graded cases.

**If skipped:**
- Creative recommendations and "what to keep visible" answers can't cite timestamps or image details.
- That affects the 30 "cite the specific timestamp, image detail, or line of copy" questions, the 20 "placement review" questions and the 19 "idea from the peer creative" questions.
- It's the first item to drop if time is short; the submission stays valid.

---

## Step 15: Evaluator (v1.2), required

**What:**
- `code/evaluation/main.py` + `checks.py` write `code/evaluation/evaluation.md`: **one verdict per scored case**, with its reason and relevant steps (SUBMISSION.md). It covers evidence, reasoning and decision.
- The checks come from the RULES.md guards and validator issues; it's rule-based with no paid judge (that's v1.3).
- It **must keep or regenerate** the "Decisions without a worked example" section (sections 1–4: the formula cases, shared caps, empty caps, bookings).

**How to tell if done:** `main.py` is non-empty, and `evaluation.md` has 500 verdict entries.

**If skipped:** the submission is incomplete; `code.zip` must contain one verdict per scored case. Running it carelessly would also overwrite the hand-kept decisions section.

---

## Step 16: Usage report (v1.2), required

**What:** generate `code/evaluation/usage_report.md` from the traces and manifest of the run that produced the submitted `output.csv`: model calls, tokens (input, cached, cache writes, output) and cost per model and in total. They must add up to the trace totals.

**How to tell if done:** the file is non-empty, and its totals equal the manifest's.

**If skipped:** the submission is incomplete (SUBMISSION.md, problem_statement.md "Token Usage"). After a `--no-llm` run, the report must still exist and say 0 calls and $0.

---

## Step 17: Solution README (v1.2), required

**What:** `code/README.md` covering:
- setup (`.venv`, `requirements.txt`, `.env` from `.env.example`)
- **one command** that reproduces `output.csv`
- how comparison results are used
- how the evaluator reviews decisions
- model costs and nondeterminism

**How to tell if done:** `code/README.md` exists with these sections.

**If skipped:** the submission is incomplete, and reviewers can't reproduce the run.

---

## Step 18: Packaging and upload (v1.2), required

**What** (SUBMISSION.md; RULES #38–41):
1. Stage `code/` contents in a clean `submission-stage/`: agent, evaluator, prompts, `config.toml`, `requirements.txt`, README, scored traces, both reports. Leave out `.env`, `.venv`, `__pycache__` and nested archives.
2. Build a fresh `code.zip` from inside `submission-stage/`, list it, **extract it to a clean folder and run the README command**.
3. Export agent traces per `agent_trace_instructions.md` to `agent-trace.zip`, then run `python -m zipfile -c chat_transcript.zip log.txt agent-trace.zip` and check the listing.
4. Upload `output.csv`, `code.zip` and `chat_transcript.zip`: manually on the HackerRank challenge page, or with MCP-assisted upload. Then complete the AI interview.

Keep `log.txt`, the staged traces and the zips out of git. Leave `dataset/` unchanged.

**How to tell if done:** the user confirms the upload.

**If skipped:** no submission. A `code.zip` that fails the clean-folder run, or that contains `.env`, is a disqualifying risk.

---

## Steps 19–23: Toward v2 (optional, after submission)

| No. | Step | What | If skipped |
|---|---|---|---|
| 19 | v1.3 Evaluator judge | Model judge for text claims (does the cited timestamp or copy line support the claim?), on a model different from the planner; calibration script (passes the 37 samples, catches ≥80% of deliberately broken versions) | You can't tell whether steps 20–23 help. Do this first if only one optional step fits. |
| 20 | v1.4 Test Designer | Proposed tests move out of the Composer; Python computes cost and deadline, the model writes arms and decision rule; the rest of the step 10 what-ifs | Test cost and timing stay the easiest numbers to get wrong inside one large prompt |
| 21 | v1.5 Analyst | Completed A/B findings move out of the Composer | Element credit without isolation (RULES #15) is more likely |
| 22 | v1.6 Critic loop | Model critic on top of validate; sends a case back to the failing stage once | Fewer self-corrections; only worth it once stages are split |
| 23 | v1.7 Cost and speed | Router, content-hash cache, OpenAI Batch (half price), per-stage usage breakdown | Higher cost and slower runs; same output |

---

## Known gaps that no step above closes

See `SUMMARY_v1.1.md` §8 for details:
- the open rule questions RULES #32–37
- `fits_deadline` estimation
- when to use `partial_window` and `projected`
- rounding, order and tie-break conventions
- peer-only scopes (45 with `case_id` null)
- SDK parse failures lose that call's usage
- the five formula-decided cases (c70, c74, c348, c422, c634)
- 26 + 18 + 80 decisions with no worked example (`evaluation.md`)
- scratch check scripts outside the repo
