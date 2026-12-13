# PLAN — "Are the Campaigns Working?" (HackerRank Orchestrate, Dec 2026)

The full challenge rules are in `problem_statement.md`, `README.md`, `SUBMISSION.md`, `dataset/output_json.md` and `AGENTS.md`. The business rules we follow, with sources and the test that guards each one, are in **`RULES.md`** (loaded every session through `CLAUDE.md`). This file holds decisions, status and next steps.

**Goal:** an agent that plans each of the 500 requests in `dataset/marketing_requests.csv`: which ads to fund, where, and how much, plus creative edits and A/B tests. It writes `output.csv` at the repo root from a real run, never edited by hand. The submission also needs an evaluator (one verdict per case), a usage and cost report, scored traces, a README, `log.txt` and the agent traces.

**Working rules from the user:** ask instead of assuming; use Python; keep the design modular and self-explaining (traces); use the Skills folder structure only where it helps scaling; append every turn to `log.txt` as `AGENTS.md` requires.

## 1. Decisions

| Topic | Decision |
|---|---|
| Architecture | **Sequential** multi-agent pipeline (no hierarchical version). Python computes every number; the model only reads questions and writes text. |
| Roadmap | v1.0 deterministic core → v1.1 Parser + Composer → v1.2 Creative Inspector + evaluator + README (**first submission**) → v1.3 judge + calibration → v1.4 Test Designer → v1.5 Analyst → v1.6 Critic → v1.7 router, cache, batch (= v2). Each step after v1.2 is optional and keeps the project submittable. |
| Provider | OpenAI, **$100 of credits**, Responses API (`client.responses.parse(..., text_format=PydanticModel)`, result in `resp.output_parsed`). |
| Models | `gpt-6-luna`: Parser, Composer, Critic. `gpt-6.1-terra`: Test Designer, Analyst, evaluator judge (must differ from the planner model). `gpt-6.3-astra`: Creative Inspector (once, cached) and escalations. About $40 for the whole project. |
| Prices ($/1M in / cached / 30m write / 12h write / out) | luna 0.10/0.01/0.125/0.25/0.50 · terra 1.00/0.05/1.25/2.50/5.00 · sol 2.00/0.10/2.50/5.00/10.00 · astra 8.00/0.40/10.00/20.00/40.00. Cache writes replace the input price (not added on top); 30m is the default retention and the only one used. Batch is half price. Source: developers.openai.com/api/docs/pricing and the prompt-caching guide (2026-12-13). `input_tokens` includes cached and written tokens, which don't overlap (guide's usage example: ordinary = `12000 - 4000 - 7000`; verified word for word 2026-12-13). `usage_mismatch` stays as a sanity check. |
| Capabilities | All four models: image input, structured outputs, 1.05M context, 128K output, Batch. **No video input**, so videos are cut into frames with ffmpeg. Use the Responses API throughout (terra's tool calling needs it). |
| Spending room (RULES.md #28, #31a) | **User decision 2026-12-13:** room for a pair = min(scope cap if present, ad limit in force if present, room left in a shared cap stated in the question, remaining budget). An empty scope cap means no scope cap, never $0. It replaced the earlier reading ("no cap and no ad limit → $0"). Checked: 0 of 68 eligible sample scopes have an empty cap; all 80 are in graded cases; 0 of 37 sample questions state a shared cap, 18 graded ones do. No worked answer covers either, so the cases are listed in `code/evaluation/evaluation.md` under "Decisions without a worked example". Guards: validator `scope_cap_exceeded`, `ad_limit_exceeded`, `shared_cap_exceeded`. |
| Spend safety | `max_run_usd` hard cap per run in `code/config.toml`, plus spending limits on the OpenAI account. Always run the 37 samples before a full run. |
| Model escalation | Per stage: try the stage model, retry once on it, escalate once to `escalate_to`, then fall back to the template text. |
| Structured-output schemas | Every field required; use Optional for nullable values; no defaults and no free-form dicts. |
| Testing | Every rule in RULES.md names its guard. After each logic change: `test_samples.py`; after store changes: `test_store_asof.py`; after each full run and before submitting: `test_output_csv.py`. Run `--self-test` only after changing the checker. |

## 2. Current status

**Environment**
- Use `.venv/Scripts/python.exe` (Python 3.12.10, pydantic 2.14.4, openai 3.68.0).
- Set `PYTHONIOENCODING=utf-8` when printing dataset text on Windows.
- `.env` holds `OPENAI_API_KEY`. Never open or print it.
- Branch `main`. `output.csv`, `log.txt`, `.env` and `.venv` are gitignored. So are `COMPROMISES.md` (uncommitted `.gitignore` change) and every `*.json` except `code/tests/gold_intents.json` (exception added 2026-12-13, user OK).
- Last commit `486bc58 v1.1`. Steps 5 and 6 are uncommitted; the user is committing them (2026-12-13).
- Companion files: `REMAINING_STEPS.md` (steps 5–23), `COMPROMISES.md` (one section per session and step; read it before starting a step), `SUMMARY_v1.1_step6.md` (current hand-off, with §9 "Decisions that can hurt the architecture"; `SUMMARY_v1.1_step5.md` and `SUMMARY_v1.1.md` are superseded).

**v1.0: done and verified (no model calls)**
- Pipeline: evidence (`data/store.py` with the `as_of` cut) → metrics → greedy allocation → template composer → validator → CSV writer, with a trace per case in `code/traces/`.
- `tests/test_samples.py`: **37/37** sample cases match (allocations, unallocated amount, 270 metric entries).
- `tests/test_store_asof.py`: passes on all 537 requests and fails when the cut is broken.
- `tests/test_output_csv.py`: checks header, 500 rows, `case_id` coverage, JSON shape, UTF-8, LF, and `unallocated_budget_usd` written as a plain number (`15`, not `15.0`; fixed in `csv_writer.py` on 2026-12-13). `--self-test` builds 18 broken copies in a temp folder and confirms each is rejected with the right message.
- Full run: 500 valid rows, 0 validator issues (last run 2026-12-13, after the spending-room change).
- Run: `python code/main.py` · `python code/tests/test_samples.py --verbose` · `python code/tests/test_store_asof.py` · `python code/tests/test_output_csv.py [--self-test]` · `python code/tests/test_booking_terms.py` · `python code/tests/test_parse_check.py` (after Parser changes).
- Code map:
  - `code/core/`: contracts, trace, pipeline, csv_writer, `config.py`, `llm/` (v1.1)
  - `code/data/store.py`
  - `code/skills/`: `evidence/` (+ `question_caps.py`), `metrics_allocation/`, `compose_plan/template.py`, `validate/`, `parse_request/` (v1.1, not wired in yet)
  - `code/tests/`, `code/evaluation/evaluation.md` (decisions section only so far)

**RULES.md: written.** 44 items: A. documented rules (1–22 plus 15a, 15b, with sources and guards), B. inferred rules (23–31 plus 31a), C. open questions (32–37), D. submission and process (38–41).

**v1.1: in progress**
- **Model layer: done 2026-12-13, checked offline (no network, no spend).** Each file was shown to the user before writing.
  - `code/config.toml`: run settings, model prices including cache writes, `[stages.parse]` and `[stages.compose]` on luna, effort low, escalate to astra.
  - `code/core/config.py`: TOML + `.env` loader; checks every stage model has a price at start-up.
  - `code/core/llm/base.py`: UsageMeter (thread-safe, reserves each call's worst case under `max_run_usd`), `call_stage` (try → retry → escalate → `None` = template), every attempt in `trace.llm_calls` with tokens (input, cached, 30m/12h writes, output), cost, ms; issues `llm_fallback`, `llm_budget_exceeded`, `usage_mismatch`.
  - `code/core/llm/openai_client.py`: `responses.parse`, `store=False`, `prompt_cache_key`, SDK `max_retries=3`; incomplete, refusal or missing parse → `LLMOutputError` with usage. Known gap: an SDK-side parse failure loses that call's usage.
  - `code/core/llm/__init__.py` (`make_client`, lazy openai import); `requirements.txt` adds `openai>=3.68,<4`.
- **Parser files: written 2026-12-13, checked offline, not wired into the pipeline.** `skills/parse_request/`:
  - `instructions.md` (rules 1–10; step 6 generalized rules 4, 5 and 10), `schema.py` (`Intent`, strict schema, `CHECKED_FIELDS`, `SHOWN_FIELDS`), `SKILL.md`.
  - `skill.py`: `run()` → `Intent` or `None`; `check()` verifies the model's answer in Python. Failures drop the item (issues `parse_unquoted`, `parse_unknown_id`, `parse_unstated_number`, `parse_bad_date`, `parse_closed_market`). Repairs with exactly one answer are trace decisions (`parse_repaired`): case/spacing of IDs and regions; a test price or result date whose quote is off but whose numbers or date are written in the question. Closures, conditions and minimum outcomes are drop-only. A closure missing some of its region's scopes is flagged `parse_closure_incomplete` and kept as given (step 6).
  - Checks: strict schema (5 objects, all fields required, no extras); 22/22 made-up-Intent and fake-client checks on c04, c121, c88 (step 3, scratch); `code/tests/test_parse_check.py` (step 6, repo test).
- **Shared caps and spending room: done 2026-12-13.** `skills/evidence/question_caps.py` reads the shared cap from the question in Python; `allocate()` uses the room formula; validator `shared_cap_exceeded`. Full run vs the previous output: 30 cases changed: 9 shared-cap overspends fixed ($15 each now unallocated), 16 of 18 no-cap/no-limit cases now funded ($1,940 moved), and 5 cases with one uncapped scope where only the weaker ad has a signed limit (c70, c74, c348, c422, c634; user kept the formula).
- **Spec for v1.1 (user, 2026-12-13).** Pass checks: every JSON cell parses and matches the format; the parsed intent (open/closed scopes, test prices, deadline) is correct on the 37 samples; traces record token counts. Config stays TOML (not YAML). Intent answer key: `code/tests/gold_intents.json` + `code/tests/test_intent.py`, the user reviews the 37 entries.

## 3. Next steps

**5-hour plan (agreed 2026-12-13): finish v1.1, then the full v1.2 from the roadmap, then submit.**

| Time | Work |
|---|---|
| 0:00–0:45 | v1.1 step 5: question and ad-limit text that moves money (26 graded cases: 10 single blocks, 10 contribution terms in `ad_limits.reason`, 6 contribution stated in the question) |
| 0:45–1:35 | v1.1 steps 6–8: Parser rules, answer key for 37 samples + 8 graded only, one paid Parser run (~$0.10) |
| 1:35–2:00 | v1.1 steps 9 and 12: wire the Parser into `pipeline.py`; runner with token counts |
| 2:00–2:30 | v1.1 step 11: model Composer. Step 10 shrinks to test cost and timing (RULES #16–17); the other what-ifs move to v1.4 |
| 2:30–3:10 | v1.2: `skills/creative_inspect/` (frames, astra, cached) |
| 3:10–3:30 | Step 13: full run on 500 cases (~$1–2) |
| 3:30–4:20 | v1.2: `evaluation/main.py` + `checks.py`, then `evaluation.md`, `usage_report.md` and README |
| 4:20–4:50 | Packaging; `code.zip` extracted to a clean folder and run; **submit** |
| 4:50–5:00 | Buffer |

If time runs short, drop the Creative Inspector first. Each block still ends with its check, and the user approves rule texts and each paid run.

**Lessons from 2026-12-13 that shape the rest of v1.1**
- **Question text does move money.** The first scan said it didn't, because it only looked for twists we already knew. A scan of sentence patterns found the shared cap (18 graded questions, 9 overspent). The 500 questions are built from templates: 625 sentence patterns, 75 of them in 5+ questions, and 389 questions use at least one of those. Reviewing patterns, not single questions, is how to find the rest.
- **Rulings belong in `instructions.md`, not only in the answer key.** A ruling the model never sees overfits the 45 gold cases.
- **On a cap, dropping is the unsafe direction.** A dropped closure or minimum leaves spend as Python set it. A dropped cap allows overspending. Caps are read in Python first, with the model as a second opinion.
- **Counted, not assumed.** Coverage claims ("no sample has X") are checked against the data and written down with the counts.

**v1.1 workflow, in order.** Each step is shown to the user before writing, ends with its check, and is logged. Status: ✅ done · ▶ next · ☐ to do.

1. ✅ RULES.md fixes: rule 3, new 15a/15b, then #28 (spending room) and #31a (shared caps).
2. ✅ Model layer (`core/config.py`, `core/llm/`), checked offline.
3. ✅ Parser files (`schema.py`, `skill.py`, `SKILL.md`, `instructions.md` rules 1–10), checked offline 22/22.
4. ✅ Shared caps read in Python, spending-room formula, validator `shared_cap_exceeded`. Full run: 0 issues, 30 cases changed, all explained.
5. ▶ **Template review ($0).** Tag each of the 75 repeated sentence patterns as *no effect*, *text only* or *moves money*. Show the table first.
   - **Done 2026-12-13:** table shown (re-derived: 652 patterns, 71 in 5+ questions; 37 no effect, 17 text only, 14 move money). Found that `ad_limits.reason` text also moves money. `skills/evidence/booking_terms.py` + RULES #31b + validator `booking_split`, `booking_net_not_positive`, `terms_unparsed`; shared-cap and question terms now cited to the case. Full run: 0 issues, 37/37; 25 cases changed money (10 single blocks, 9 reservations, 6 question terms; c470 stays $0, both nets negative), 19 changed citations only.
   - **Fixes, 2026-12-13:** new `code/tests/test_booking_terms.py` (4 cases end to end, as_of handling, 3 validator checks; run after logic changes); citations: the chosen booking is cited with its signed text, no case_id under an "outcomes" label; "net -$X"; `evaluation.md` section 4 (the 26 cases) and 6 stale section-3 rows fixed. `decision_metrics` keeps historical values (user decision). Full run: no money change; 0 issues; all four tests pass.
   - **Left in step 5:** the "Account note: Use the available room in each approved market" pattern (34) and the "placement review" pattern (20); recheck "Require at least N confirmed outcomes" on c70 and c74; review the other `ad_limits.reason` templates (214).
   - Patterns already seen: "Use delivery_# as the reference extract" (57), "Require at least # confirmed outcomes" (40), "Account note: Use the available room in each approved market…" (34), "The shared cap…" (18, done).
   - For each *moves money* pattern: a Python reader where the wording is fixed, and a validator check that reads the question, so all 500 are checked at no cost.
   - **Check:** 37/37 still pass; full-run diff shows only cases the new checks explain.
6. ▶ **Parser rules, generalized.** Written 2026-12-13 (third session) on the user's "go ahead", using the texts proposed in `SUMMARY_v1.1_step5.md` §7 (`instructions.md`, schema descriptions, `SKILL.md`). The diff was not shown before writing (COMPROMISES.md S6-C1):
   - rule 10 rewritten: a region counts only if named with a booking verb; short forms of exactly one listed region count; regions named as blockers, background or accounting are left out; if no region is named, `[]`.
   - rule 4: list every scope in a closed region, eligible or not. `check()` flags a closure that misses some of its region's scopes (`parse_closure_incomplete`) and keeps it as given; it never widens a closure (user decision 2026-12-13: widening on a wrong region would move money).
   - rule 5: "required/minimum/at least" → `min_media_per_arm_usd`; "costs/reserve at" → `media_per_arm_usd`.
   - **Check:** new `code/tests/test_parse_check.py` (offline, $0): strict schema, rule texts present, on c04/c19/c23 a partial or empty closure is flagged and kept, a complete one is clean, a closed region stays out of markets, an unquoted closure is dropped; c35 narrower closure unchanged. Fails (5 problems) if the auto-widening is put back. All five tests pass.
   - **Known gap:** Python does not enforce rule 10's "short form of exactly one listed region" (it only accepts listed names); overlaps such as New York / New York City and Boston / Massachusetts are where it could matter.
   - **To close step 6 (user):** (1) review `git diff code/skills/parse_request/` before step 8 (S6-C1); (2) ~~Intent `shared_caps` / bookings / unit values as a second opinion~~ **decided no (user, 2026-12-13, S6-C6):** the Python readers stay the only readers of these wordings; `shared_cap_unparsed` / `terms_unparsed` flag misses.
   - **Compromises:** COMPROMISES.md, section "Session 2026-12-13 (third session) — Step 6", S6-C1 to S6-C7 (4 resolved, 3 open: S6-C1, S6-C4, S6-C5).
7. ✅ **Answer key.** `code/tests/gold_intents.json`:
   - **Done 2026-12-13 (fourth session).** 50 cases: 37 samples, 8 graded, 5 template cases (c70, c109, c122, c50, c37). Rulings written into rule 10 (user): class A ("describes the evidence, a team…") → `[]`; class B (plain words for placing money: buy, split, renew…) → regions included. `test_intent.py` checks the key offline ($0: data, quotes, numbers, dates, `check()` round trip); `--cached` / `--live` / `--fresh` compare the Parser's answers. **Still open:** the user's review of the 37 sample entries.
   - **Started 2026-12-13 (fourth session).** `.gitignore` exception `!code/tests/gold_intents.json` added (user OK). S6-C1 (diff review) to settle before step 8. S6-C6 decided no (user), so the key has no shared_caps / bookings / unit-values fields. Plan: draft gold_intents.json (45+ cases) → user reviews the 37 sample entries → `test_intent.py` (offline, $0).
   - **Case facts found this session:** no case lists two regions where one name contains the other, so New York / New York City never meet in one case; the overlap cases are short forms used in a booking request: "New York and Chicago allocation" with only "New York City" listed (c02), "LA wants to fill" with Los Angeles + Orange County listed (c513; nested pair also in c23, c122, c232). c164, c305, c50 and c88 mention New York but not as a short form in a booking request. Duplicate questions: c121 = c414, c91 = c113, c122 = c446.
   - The 37 samples plus the 8 graded (c121, c91, c88, c433, c55, c513, c209, c43), plus one or two cases per template from step 5. These replace the random holdout.
   - Every expected value follows from a written rule, with no per-case rulings.
   - Then `code/tests/test_intent.py`: it fails on `CHECKED_FIELDS` and shows `SHOWN_FIELDS`.
   - **From step 6:** include cases for each new rule: c13 and c19 → `markets_to_book: []`; per-arm minimums (c121, c91, c637) vs a per-arm cost (c636); at least one overlapping-region case (New York / New York City, or a nested region) for rule 10's short-form clause (S6-C4, S6-C5).
   - ~~Before writing: add the `.gitignore` exception~~ done 2026-12-13 (`git check-ignore` confirms the key is tracked, other `*.json` stay ignored).
8. ✅ **First paid run of the Parser** (luna; about $0.10 for 45–60 cases).
   - **Done 2026-12-13 (fourth session), $0.078 over 4 runs of 50 cases.** Low effort: 37/50, then 40/50 after the rule 10 fixes and `parse_unnamed_market` in `check()`. Medium effort (now in `config.toml`): 41/50 and 40/50. 0 fallbacks, 0 repairs; about 3 of 50 answers differ between identical runs.
   - **Misses explained:** the same 7 `markets_to_book` disagreements in every run (c01, c19, c20, c23, c25, c33, c35); `markets_to_book` is trace-only (step 9), so they move no money. c637: the model's $25 minimum is right, but its quote lacks the number and `check()` nulls it (`parse_unstated_number`). **Fixed 2026-12-13 (fourth session):** when a real quote misses a number written in the question, `check()` widens it to the shortest run of sentences that holds the quote and every number (`parse_repaired`); a number written nowhere is still nulled. `test_parse_check.py` covers it; case_637 now gets estimated $50, available $30, fits_budget false, as in the sample.
   - Retry-with-feedback: agent's recommendation, not yet a user decision: not worth adding (0 repairs; the misses repeat, they are not random).
   - `test_intent.py --live` saves the Intents to a cache, so reruns are free.
   - Fix the prompt, then repeat.
   - **Check:** the checked fields are correct, or each miss is explained.
   - Count the drops and repairs to decide whether retry-with-feedback is worth adding.
9. ✅ **Apply the Intent** in metrics and allocation, wired into `pipeline.py`.
   - **Done 2026-12-13 (fourth session).** Decisions (user, "go with the recommendations"): a region closure closes every scope of the region, even ones not listed (S6-C3 resolved); "Require at least N confirmed outcomes before funding an unproven option" is checked per (ad, scope) pair (reason `below_min_outcomes`); `markets_to_book` is recorded in the trace only and never limits funding. A closed ad gets $0 in the closure's scopes, or everywhere if none is named; a closed booking is not bookable. Validator: `closed_in_question`, `below_min_outcomes`. Rationale and evidence_refs mention both, only when the question sets them.
   - **Check met:** `test_samples.py --llm` 37/37 (saved answers, $0); c04, c19, c23 closures match the $0 caps already in the data; 13 graded cases with saved answers: no money change; made-up Intents on case_02 and case_54 exercise every path.
   - A closed market becomes a $0 scope cap.
   - A closed dealer or ad becomes a $0 ad limit.
   - A minimum number of outcomes blocks funding.
   - **From step 6:** decide what a closure flagged `parse_closure_incomplete` does: close by region, apply as listed, or not apply. As listed, money can still go to the closed region's other scopes (S6-C3).
   - This is a safeguard only: all 4 sample closures are already in the data (c04, c19, c23 as $0 caps; c35 as `ad-limit_07`), and no graded request has a real closure. c209 ("nearly out of demo slots") and c513 ("If the placement is blocked") must close nothing.
   - **Check:** 37/37; diff explained.
10. ☐ **`skills/metrics_allocation/calculations.py`.** What-ifs in Python:
    - rate with one more event, maximum tolerable events, percentage-point gap
    - outcomes per $100, net value per $
    - cost per outcome if one outcome is reversed
    - funnel share, CTA clicks per 100 playbacks
    - test cost and timing (RULES.md #16–17)
    - **Partly done 2026-12-13 (fourth session):** test cost (#16) is computed in `compose_plan/skill.py` `test_cost()`. Timing (#17) is still to do: `fits_deadline` is `null` (COMPROMISES S11-C2). The other what-ifs move to v1.4.
11. ✅ **Model Composer** (`skills/compose_plan/skill.py`): creative recommendations, proposed tests, analyzed findings, extra refs and rationale, merged with the template's numbers (RULES.md #14–20). Ref IDs not in the evidence are dropped; on failure it falls back to the template.
    - **Done 2026-12-13 (fourth session).** gpt-6-luna at low effort writes text only. Python checks every number (unbacked → the template text, or the item is dropped), every ID, copy lines, video segments and image details (Python writes the reference and its evidence ref). Proposed tests get status `proposed` and the cost fields from Python.
    - **Check met:** paid run on the 37 samples (`test_samples.py --llm --live`, user OK): 74 calls, $0.030; 37/37 money match; the model's rationale kept on 37, 0 items dropped; creative recommendations and proposed tests present or absent as in the sample on 37/37 (7 and 7). References used: 4 copy lines, 2 video segments, 1 image detail. One gap: case_637's test cost fields are `null`, because the Parser nulls its $25 minimum (open c637 item, step 8).
12. ✅ **Runner:** ThreadPoolExecutor; `--no-llm`, `--cases` and `--limit` flags; per-model usage in the run manifest; `test_samples.py --llm`. **Check:** `--no-llm` output is byte-identical to the current `output.csv`.
    - **Done 2026-12-13 (fourth session).** `main.py` v1.1, plus `--workers` (default `[run] concurrency`). `run_manifest.json` carries the version, workers, stage settings and tokens and cost per model. `test_samples.py --llm` replays saved answers through `core/llm/cache.py` and never calls; `main.py` never uses the cache.
    - **Check met:** `--no-llm` output byte-identical to `output.csv` with 1 and 8 workers. Paid smoke run (user OK) on case_43, case_54, case_88: 3 calls, 0 failed, 6,540 input tokens (6,188 from the prompt cache), 2,274 output, $0.0012; money identical to v1.0, one new evidence line on case_43 (its minimum of 9).
13. ☐ **Full run** (estimated $1–2, under the `max_run_usd` $5 cap).
    - **Done when:** 37/37 pass, `test_output_csv.py` passes, validator 0 issues, and the 500-row diff changes only cases the Intent explains.
**v1.2 (first submission), after v1.1:**
   - ✅ Creative Inspector (frames → tags with timestamps, cached) for RULES.md #18–19.
     - **Done 2026-12-13 (fourth session).** `skills/creative_inspect/`: ffmpeg (imageio-ffmpeg) cuts one frame at the midpoint of each segment window; gpt-6.3-astra at low effort; `run.py` saves `tags.json` (tracked in git) once; the pipeline only reads it. Carousels (several images in one `media_path`) are one call each.
     - **Check met:** 3-file pilot shown to the user ($0.093), then the full run (user OK): 66 files (28 videos with 127 frames, 38 images), 0 failed, 0 issues, $1.28 in total. `--no-llm` output still byte-identical; all 8 tests pass. Compromises S11-C1 to S11-C5.
   - Evaluator (`code/evaluation/main.py` → `evaluation.md`): one verdict per case on evidence, reasoning and decision, using the RULES.md guards. It must keep, or regenerate, the "Decisions without a worked example" section (5 + 18 + 80 cases from #28 and #31a).
   - `usage_report.md` generated from the traces.
   - README.
   - Packaging per `SUBMISSION.md` (RULES.md #38–41).

**Optional:** refactor offered earlier: a `@traced_stage` decorator instead of the `trace.stage()` context manager.

## 4. Open questions and known gaps

Open rule questions are tracked in **RULES.md §C (#32–37)**: net value without outcome value, `remaining_capacity` → dollars, `max_confirmed_outcomes` ranking, pooling deliveries, comparable peer windows, `measurement_definition` mismatches.

Gaps not covered there:
- **Conditions written only in the question** (RULES.md #31: closed markets, "require ≥8 confirmed outcomes", "Account note…") are ignored until the v1.1 Parser is wired in (step 9). Shared caps are already handled in Python (#31a). For closures this costs nothing today: every sample closure is already in the data as a $0 scope cap or $0 ad limit, and no graded request has a real closure (checked 2026-12-13). The other 74 repeated sentence patterns are not reviewed yet (step 5).
- **Peer ads:** only those that ran in the case's own scopes are found. How peer-only scopes (`case_id` null, 45 scopes) link to a case is unresolved.
- **Also unconfirmed:** estimating `fits_deadline`; when to use `partial_window` and `projected`; whole-dollar rounding, JSON entry order, tie-breaking.
- **Template text:** the text fields are templates, and `creative_recommendations` is always `[]` until v1.1 and v1.2.
- **Not started:** the evaluator, `usage_report.md` and the README. `code/evaluation/evaluation.md` holds only the "Decisions without a worked example" section; `main.py` and `usage_report.md` are empty starters.
- **Five cases decided by formula, intent unknown:** c70, c74, c348, c422, c634. Each has one uncapped scope where only the weaker ad has a signed limit at about half the budget; the better ad now takes the whole budget. Listed in `evaluation.md`.