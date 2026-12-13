# parse_request: read the question into an Intent

**What it does:** the model reads one request's question text and extracts what it adds to the structured fields. It extracts only: no planning, ranking or arithmetic. Python then checks every item against the case, and keeps only what it can verify.

**Stage:** `[stages.parse]` in `code/config.toml` (gpt-6-luna, effort low; retry once, escalate once to gpt-6.3-astra, then fall back).

## Files
| File | Role |
|---|---|
| `instructions.md` | The model's prompt (rules 1–10). Same text for every case, so it can be cached (`prompt_cache_key = parse-v1`). |
| `schema.py` | `Intent` and its parts; strict structured-output schema. `CHECKED_FIELDS` / `SHOWN_FIELDS` for `test_intent.py`. |
| `skill.py` | `run(pack, trace, client=, meter=, config=)` → `Intent` or `None`; `check()` holds the Python checks. |

## Input → output
- **In:** the question, `as_of`, `decision_deadline`, `budget_usd`, the case's scope list and campaign ads (`build_input`).
- **Out:** an `Intent` with summary, markets_to_book, closures, min_confirmed_outcomes, test_pricing, result_deadline, conditions, asks, missing_evidence.
- **`None`:** the model stage failed or the run hit `max_run_usd`. The case runs on the structured fields alone, exactly as v1.0.

## What Python checks (RULES.md #31)
| Field | Check | If it fails |
|---|---|---|
| closures | quote is in the question | dropped (`parse_unquoted`) |
| closures, conditions: IDs and regions | listed for this case; case and spacing repaired only if exactly one match | repaired (`parse_repaired`) or dropped (`parse_unknown_id`) |
| closures: scope_ids | when the region is valid, lists every scope in that region, eligible or not (rule 4) | flagged (`parse_closure_incomplete`), kept as given: widening a closure on a wrong region would move money |
| markets_to_book | listed region; not also closed (rule 10) | repaired, dropped, or kept in closures only (`parse_closed_market`) |
| markets_to_book | written in the question: name, short form or initials (rules 1, 10) | dropped (`parse_unnamed_market`) |
| min_confirmed_outcomes | number written in the question | set to null (`parse_unstated_number`) |
| test_pricing | quote in the question; else re-quoted if every number is written in the question; each number in its quote | re-quoted (`parse_repaired`), number set to null, or dropped |
| result_deadline | real YYYY-MM-DD date; quote in the question, else re-quoted if the month and day are written | date set to null (`parse_bad_date`), re-quoted, or dropped |
| conditions | quote in the question | dropped |

Failures are trace **issues**; repairs are trace **decisions** with old and new value. Closures, conditions and minimum outcomes are drop-only, because a false closure or minimum moves money (c209 and c513 are traps).

## Trace
- `stages[]`: `parse_request` with the checked Intent and `raw_changed`.
- `llm_calls[]`: one entry per attempt with model, tokens (input, cached, cache writes, output), cost and ms.
- `issues[]` / `decisions[]`: the codes above.

## Tests
- `code/tests/test_intent.py` (planned): the five checked fields against `code/tests/gold_intents.json` (37 samples + 8 graded requests).
- `code/tests/test_parse_check.py` (offline, $0): strict schema, rule texts in `instructions.md`, and `check()` on made-up Intents for c04, c19, c23, c35. Run after changing `instructions.md`, `schema.py` or `skill.py`.

## Not its job
Applying the Intent to caps and limits (the next step), eligibility (scope list), any number the plan reports (Python).
