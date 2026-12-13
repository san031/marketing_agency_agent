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
| Prices ($/1M in / cached / out) | luna 0.10/0.01/0.50 · terra 1.00/0.05/5.00 · sol 2.00/0.10/10.00 · astra 8.00/0.40/40.00. Batch is half price. Source: developers.openai.com/api/docs/pricing (2026-12-13). |
| Capabilities | All four models: image input, structured outputs, 1.05M context, 128K output, Batch. **No video input**, so videos are cut into frames with ffmpeg. Use the Responses API throughout (terra's tool calling needs it). |
| Missing scope cap | **RULES.md #28 (Option A).** Eligible scope without `max_spend_usd`: the ad limit applies; with no ad limit, $0. User decision, 2026-12-13. Touches 80 scopes in 73 cases; changes the outcome only for the 18 scopes with no ad limit, 14 of them the single eligible scope in their case (budget left fully unallocated). **Assumption:** no sample covers it; record it in `evaluation.md`. Guard: validator `spend_without_signed_limit`. Optional: a `missing_scope_cap` config flag (default `zero`) to switch and diff. |
| Spend safety | `max_run_usd` hard cap per run in `code/config.toml`, plus spending limits on the OpenAI account. Always run the 37 samples before a full run. |
| Model escalation | Per stage: try the stage model, retry once on it, escalate once to `escalate_to`, then fall back to the template text. |
| Structured-output schemas | Every field required; use Optional for nullable values; no defaults and no free-form dicts. |
| Testing | Every rule in RULES.md names its guard. After each logic change: `test_samples.py`; after store changes: `test_store_asof.py`; after each full run and before submitting: `test_output_csv.py`. Run `--self-test` only after changing the checker. |

## 2. Current status

**Environment**
- Use `.venv/Scripts/python.exe` (Python 3.12.10, pydantic 2.14.4, openai 3.68.0).
- Set `PYTHONIOENCODING=utf-8` when printing dataset text on Windows.
- `.env` holds `OPENAI_API_KEY`. Never open or print it.
- Branch `main`. `output.csv`, `log.txt`, `.env` and `.venv` are gitignored.

**v1.0: done and verified (no model calls)**
- Pipeline: evidence (`data/store.py` with the `as_of` cut) → metrics → greedy allocation → template composer → validator → CSV writer, with a trace per case in `code/traces/`.
- `tests/test_samples.py`: **37/37** sample cases match (allocations, unallocated amount, 270 metric entries).
- `tests/test_store_asof.py`: passes on all 537 requests and fails when the cut is broken.
- `tests/test_output_csv.py`: checks header, 500 rows, `case_id` coverage, JSON shape, UTF-8, LF, and `unallocated_budget_usd` written as a plain number (`15`, not `15.0`; fixed in `csv_writer.py` on 2026-12-13). `--self-test` builds 18 broken copies in a temp folder and confirms each is rejected with the right message.
- Full run: 500 valid rows, 0 validator issues.
- Run: `python code/main.py` · `python code/tests/test_samples.py --verbose` · `python code/tests/test_store_asof.py` · `python code/tests/test_output_csv.py [--self-test]`.
- Code map:
  - `code/core/`: contracts, trace, pipeline, csv_writer
  - `code/data/store.py`
  - `code/skills/`: `evidence/`, `metrics_allocation/`, `compose_plan/template.py`, `validate/`
  - `code/tests/`

**RULES.md: written.** 41 items: A. documented rules (1–22, with sources and guards), B. inferred rules (23–31), C. open questions (32–37), D. submission and process (38–41).

**v1.1: in progress**
- Written: `code/config.toml` (run settings, model prices, `[stages.parse]` and `[stages.compose]` on luna, effort low, escalate to astra). Nothing loads it yet.
- **Declined by the user, not written:** `code/core/config.py`, `code/core/llm/__init__.py`, `code/core/llm/base.py` (UsageMeter, BudgetExceeded, LLMOutputError, `call_stage`) and `code/core/llm/openai_client.py`. No reason given; confirm the approach before rewriting them.
- `code/requirements.txt` still lists only pydantic; `openai` needs adding.

## 3. Next steps

1. ~~Fix RULES.md~~ **done 2026-12-13:** rule 3 reworded (c01 `secondary-report_04` pending and cited, `_05` cut), new rules 15a (analyzed findings) and 15b (proposed `decision_rule`), assumption note on rule 28. New rules are numbered 15a/15b so existing references stay valid.
2. Finish v1.1:
   - **Model layer:** `core/config.py` (TOML + `.env` loader), `core/llm/base.py`, `core/llm/openai_client.py`. Every call is recorded in `trace.llm_calls` with model, tokens (including cached), cost, ms and attempt.
   - **Parser** (`skills/parse_request/`: SKILL.md + skill.py) produces an `Intent`: summary, closed_regions, excluded_ad_ids, min_confirmed_outcomes, test_pricing (per-arm, fees, minimum per arm, result date), wants, unsupported_constraints. Implements RULES.md #31.
   - **Apply the Intent** in metrics and allocation (closed regions, excluded ads, minimum outcomes), without changing the 37/37 sample results.
   - **`skills/metrics_allocation/calculations.py`:** what-ifs computed in Python. Rate with one more event, maximum tolerable events, percentage-point gap, outcomes per $100, net value per $, cost per outcome if one outcome is reversed, funnel share, CTA clicks per 100 playbacks, test cost (RULES.md #16–17).
   - **Model Composer** (`skills/compose_plan/skill.py`): creative recommendations, proposed tests, analyzed findings, extra refs and rationale, merged with the template's numbers. Follows RULES.md #14–20. Any ref ID not found in the evidence is dropped. Falls back to the template on failure.
   - **Runner:** ThreadPoolExecutor; `--no-llm`, `--cases` and `--limit` flags; per-model usage in the run manifest; `test_samples.py --llm`.
   - **First paid run:** the 37 samples on luna (under $0.10; the user agreed).
   - **Done when:** 37/37 still pass, `test_output_csv.py` passes on the full run, and the 500-row diff against v1.0 changes only cases the Intent explains.
3. v1.2:
   - Creative Inspector (frames → tags with timestamps, cached) for RULES.md #18–19.
   - Evaluator (`code/evaluation/main.py` → `evaluation.md`): one verdict per case on evidence, reasoning and decision, using the RULES.md guards; lists rule #28 cases as an assumption.
   - `usage_report.md` generated from the traces.
   - README.
   - Packaging per `SUBMISSION.md` (RULES.md #38–41).
4. Optional refactor offered earlier: a `@traced_stage` decorator instead of the `trace.stage()` context manager.

## 4. Open questions and known gaps

Open rule questions are tracked in **RULES.md §C (#32–37)**: net value without outcome value, `remaining_capacity` → dollars, `max_confirmed_outcomes` ranking, pooling deliveries, comparable peer windows, `measurement_definition` mismatches.

Gaps not covered there:
- **Conditions written only in the question** (RULES.md #31: closed markets, "require ≥8 confirmed outcomes", "Account note…") are ignored until the v1.1 Parser, so some scored allocations are likely wrong now.
- **Peer ads:** only those that ran in the case's own scopes are found. How peer-only scopes (`case_id` null, 45 scopes) link to a case is unresolved.
- **Also unconfirmed:** estimating `fits_deadline`; when to use `partial_window` and `projected`; whole-dollar rounding, JSON entry order, tie-breaking.
- **Template text:** the text fields are templates, and `creative_recommendations` is always `[]` until v1.1 and v1.2.
- **Not started:** the evaluator, `usage_report.md` and the README (`code/evaluation/` holds empty starter files).