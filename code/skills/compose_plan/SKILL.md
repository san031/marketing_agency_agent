# compose_plan: write the row's text

**What it does:** `template.py` builds the whole row in Python (every number, ID and a plain rationale). The model Composer then writes the text fields from the same facts: rationale, creative recommendations, proposed tests, findings for completed tests, extra evidence refs. Python checks each part on its own and keeps the template's version of anything that fails. The model never sets a number, an ID, an allocation or a test cost.

**Stage:** `[stages.compose]` in `code/config.toml` (gpt-6-luna, effort low; retry once, escalate once to gpt-6.3-astra, then the template row).

## Files
| File | Role |
|---|---|
| `template.py` | v1.0 composer: the full row from computed results; the fallback for every text field. |
| `derived.py` | `derived_facts(pack, metrics)`: follow-up numbers for every placement and video segment (outcomes per $100, one outcome reversed, rate with one more event, margin to the limit, most further events, funnel shares, CTA clicks per 100 playbacks). |
| `instructions.md` | The model's prompt (rules 1–11). Same text for every case (`prompt_cache_key = compose-v1`). |
| `schema.py` | `Composition` and its parts; strict structured-output schema. |
| `skill.py` | `run(pack, metrics, alloc, intent, row, trace, client=, meter=, config=)` → row; `build_input()`, `test_cost()`, `check()`, `test_conditions()`, `apply_test_conditions()`, `check_test_asked()`. |

## Input → output
- **In** (`build_input`): question, request goal and limits, the Parser's reading (asks, conditions, missing evidence, result deadline, minimum outcomes), the plan (allocations, unallocated), every placement's metrics and why it was or was not funded, the `derived` follow-up numbers, completed tests per arm, test cost facts, campaign ads (copy, CTA, media type, what an image shows), video segments with times, counts and what each shows (`skills/creative_inspect/tags.json`), the brief, the template rationale.
- **Out:** the template row with the checked text merged in.
- **Fallback:** the model stage failed or the run hit `max_run_usd` → the template row, unchanged.

## What Python checks
| Part | Check | If it fails |
|---|---|---|
| every text | each number appears in the model's input (or is 0, 1, 2) | rationale / finding: template's kept; recommendation / test / ref: dropped (`compose_unbacked_number`) |
| creative recommendation | ad is a campaign ad (or null) | dropped (`compose_unknown_id`) |
| creative recommendation: video | segment in the input and of that ad | dropped (`compose_unknown_id`, `compose_bad_reference`) |
| creative recommendation: copy | copy line is in that ad's copy | dropped (`compose_bad_reference`) |
| creative recommendation: image | detail is one of that ad's saved Creative Inspector details | dropped (`compose_bad_reference`) |
| finding | comparison ID is a completed test | dropped; template finding kept |
| extra ref | source ID is a record of this case | dropped (`compose_unknown_id`) |
| proposed test with a condition | "Recommend a follow-up creative test for ad_X only if the current cohort has a settled count of zero" (20 graded cases): Python decides it from the latest outcome report of each of ad_X's deliveries (count 0, settled by `as_of`) and passes `test_conditions` to the model | unmet but a test proposed: tests dropped (`compose_test_condition_unmet`); met but none proposed: Python adds one (`compose_test_condition_added`). Either way the rationale goes back to the template's plus one sentence on the condition. Also applied when the model stage fails. |
| creative recommendation: new creative | `new_creative` has a non-empty scene, copy and CTA (RULES.md #19) | dropped (`compose_brief_incomplete`); the question asks for one (`new_creative_brief`) and none is kept: logged only (`compose_brief_missing`) |
| proposed test asked for | the Parser's asks include `propose_test`, no test is proposed, and no unmet test condition explains it | logged only (`compose_test_missing`); Python writes no test of its own |

## What Python adds
- A recommendation's `reference` (segment start–end such as `00:03–00:04`, or the copy line), its `source_id`, and an evidence ref.
- A proposed test's `status: proposed`, `comparison_id: null` and, when the question gives prices (RULES.md #16): `estimated_cost_usd` = arms × per-arm price (the stated cost, else the stated minimum) + one-time fees; `available_for_test_usd` = unallocated budget; `fits_budget`. With a result deadline, `fits_deadline: null` (no evidence gives delivery and reporting times; user decision 2026-12-13). Price in a missing source: no cost fields.
- Facts for the model's text: spare or shortfall, affordable per arm, shortfall per arm, and the `derived` numbers (`derived.py`; the formulas reproduce the worked answers' 41.51 and 28.57 claims per $100 in case_05, 5.28 and 0.71 CTA clicks per 100 playbacks in case_34, and $42 at stake per reversed order in case_27).
- A new creative's text: `proposed_change` + " Scene: … Copy: … CTA: …" from its three fields.

## Trace
- `stages[]`: `compose_model` with whether the rationale is the model's or the template's, counts kept, and parts dropped.
- `llm_calls[]`, `issues[]`: as for the Parser.

## Tests
- `code/tests/test_compose_check.py` (offline, $0): strict schema, test cost on case_636/637 against the worked samples, `check()` on made-up answers, the derived numbers against case_05, case_27 and case_34, new-creative briefs, and a test asked for but missing.
- `code/tests/test_samples.py --llm` ($0 from saved answers; `--live` PAID records missing ones): numbers still 37/37, plus whether recommendations and proposed tests appear where the samples have them, and the cost fields.

## Not its job
Any number in the plan (Python), reading the creatives (Creative Inspector), forecasts, uncertainty ranges, test sample sizes and timing (no evidence gives them).
