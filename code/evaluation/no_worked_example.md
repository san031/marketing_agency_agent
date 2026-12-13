## Decisions without a worked example

No sample in `sample_output.csv` covers these cases, so their allocations follow a rule we decided, not one we could check (RULES.md #28, #31a and #31b). Lists generated 2026-12-13 from the dataset and the `output.csv` of that day's run.

### 1. Better ad without a signed limit in an uncapped scope (5 cases)

One eligible scope with no cap and two campaign ads. Only the weaker ad has a signed ad limit, at about half the budget. Under the spending-room formula (#28) the better-ranked ad, with no limit, takes the whole budget. The earlier "$0 without a signed limit" reading funded only the limited ad. The pattern repeats across the five cases, so it may be deliberate; no sample shows which reading is intended.

| case | budget | scope | ad limit in data | before | now |
|---|---|---|---|---|---|
| case_70 | $125 | scope_351 (no cap) | ad-limit_73: ad_93 $62 | ad_93@scope_351 $62 | ad_92@scope_351 $125 |
| case_74 | $160 | scope_352 (no cap) | ad-limit_74: ad_128 $80 | ad_128@scope_352 $80 | ad_127@scope_352 $160 |
| case_348 | $150 | scope_506 (no cap) | ad-limit_105: ad_34 $75 | ad_34@scope_506 $75 | ad_33@scope_506 $150 |
| case_422 | $120 | scope_547 (no cap) | ad-limit_111: ad_05 $60 | ad_05@scope_547 $60 | ad_01@scope_547 $120 |
| case_634 | $155 | scope_653 (no cap) | ad-limit_129: ad_38 $77 | ad_38@scope_653 $77 | ad_37@scope_653 $155 |

### 2. Shared caps stated only in the question (18 cases, RULES.md #31a)

The cap in force is the latest one effective by `as_of`. v1.0 overspent the 9 marked cases by $15; the current run spends at most the cap in all 18.

| case | ads | cap in force | effective | spent now | v1.0 overspent |
|---|---|---|---|---|---|
| case_82 | ad_135 + ad_136 | $110 | 2026-10-05 | $110 | yes, $15 |
| case_143 | ad_113 + ad_114 | $145 | 2026-02-03 | $145 | no |
| case_165 | ad_135 + ad_136 | $125 | 2026-10-05 | $125 | no |
| case_207 | ad_131 + ad_132 | $105 | 2026-08-24 | $105 | yes, $15 |
| case_221 | ad_139 + ad_140 | $115 | 2026-11-10 | $115 | yes, $15 |
| case_264 | ad_24 + ad_25 | $140 | 2026-02-17 | $140 | no |
| case_332 | ad_46 + ad_47 | $105 | 2026-08-18 | $105 | yes, $15 |
| case_333 | ad_72 + ad_71 | $135 | 2026-05-18 | $135 | yes, $15 |
| case_375 | ad_113 + ad_114 | $130 | 2026-02-03 | $130 | yes, $15 |
| case_383 | ad_85 + ad_86 | $120 | 2026-11-16 | $120 | no |
| case_386 | ad_107 + ad_108 | $140 | 2026-10-20 | $140 | no |
| case_392 | ad_24 + ad_25 | $125 | 2026-02-17 | $125 | yes, $15 |
| case_401 | ad_46 + ad_47 | $120 | 2026-08-18 | $120 | no |
| case_416 | ad_107 + ad_108 | $125 | 2026-10-20 | $125 | yes, $15 |
| case_495 | ad_131 + ad_132 | $120 | 2026-08-24 | $120 | no |
| case_500 | ad_139 + ad_140 | $130 | 2026-11-10 | $130 | no |
| case_515 | ad_72 + ad_71 | $150 | 2026-05-18 | $150 | no |
| case_523 | ad_85 + ad_86 | $105 | 2026-11-16 | $105 | yes, $15 |

### 3. Eligible scopes with an empty cap (80 scopes in 73 cases, RULES.md #28)

An empty `max_spend_usd` is read as no scope-level cap, never $0. 0 of the 68 eligible scopes in the 37 sample cases have one. "Ad limit" says whether any signed ad limit exists in that scope; where none does, only the budget (and any shared cap) bounds spend.

| case | scope | ad limit in scope | allocated to this scope now |
|---|---|---|---|
| case_38 | scope_329 | no | $145 |
| case_60 | scope_342 | no | $0 |
| case_63 | scope_345 | yes | $131 |
| case_70 | scope_351 | yes | $125 |
| case_74 | scope_352 | yes | $160 |
| case_109 | scope_366 | yes | $67 |
| case_115 | scope_704 | yes | $125 |
| case_115 | scope_705 | yes | $0 |
| case_116 | scope_373 | no | $150 |
| case_118 | scope_376 | yes | $77 |
| case_119 | scope_377 | yes | $65 |
| case_168 | scope_404 | yes | $72 |
| case_179 | scope_409 | no | $125 |
| case_191 | scope_757 | yes | $75 |
| case_197 | scope_417 | yes | $142 |
| case_205 | scope_1393 | yes | $55 |
| case_210 | scope_427 | yes | $62 |
| case_224 | scope_1398 | yes | $45 |
| case_231 | scope_438 | no | $140 |
| case_235 | scope_442 | yes | $65 |
| case_254 | scope_454 | yes | $80 |
| case_263 | scope_459 | yes | $67 |
| case_281 | scope_469 | yes | $62 |
| case_298 | scope_477 | yes | $75 |
| case_312 | scope_838 | yes | $145 |
| case_312 | scope_839 | yes | $0 |
| case_319 | scope_1406 | yes | $63 |
| case_320 | scope_1407 | yes | $55 |
| case_328 | scope_1409 | yes | $90 |
| case_329 | scope_494 | no | $0 |
| case_333 | scope_1413 | yes | $85 |
| case_348 | scope_506 | yes | $150 |
| case_360 | scope_511 | no | $145 |
| case_366 | scope_517 | yes | $72 |
| case_370 | scope_883 | yes | $0 |
| case_370 | scope_884 | yes | $80 |
| case_385 | scope_890 | yes | $0 |
| case_386 | scope_1419 | yes | $80 |
| case_386 | scope_1420 | yes | $60 |
| case_398 | scope_900 | yes | $125 |
| case_400 | scope_902 | yes | $120 |
| case_408 | scope_536 | no | $145 |
| case_416 | scope_1429 | yes | $80 |
| case_416 | scope_1430 | yes | $45 |
| case_417 | scope_540 | no | $140 |
| case_422 | scope_547 | yes | $120 |
| case_423 | scope_908 | yes | $0 |
| case_432 | scope_552 | yes | $67 |
| case_436 | scope_920 | yes | $72 |
| case_440 | scope_556 | yes | $138 |
| case_453 | scope_558 | no | $130 |
| case_461 | scope_560 | no | $130 |
| case_462 | scope_939 | yes | $62 |
| case_465 | scope_1432 | yes | $88 |
| case_466 | scope_562 | no | $125 |
| case_473 | scope_952 | yes | $77 |
| case_477 | scope_568 | yes | $116 |
| case_481 | scope_572 | no | $140 |
| case_487 | scope_576 | yes | $60 |
| case_497 | scope_581 | no | $145 |
| case_499 | scope_971 | yes | $0 |
| case_514 | scope_982 | yes | $0 |
| case_515 | scope_1437 | yes | $85 |
| case_520 | scope_596 | yes | $123 |
| case_522 | scope_600 | yes | $62 |
| case_533 | scope_1442 | yes | $60 |
| case_542 | scope_606 | no | $140 |
| case_544 | scope_1006 | yes | $150 |
| case_544 | scope_1007 | yes | $0 |
| case_548 | scope_609 | no | $145 |
| case_554 | scope_617 | no | $145 |
| case_567 | scope_1025 | yes | $155 |
| case_567 | scope_1026 | yes | $0 |
| case_571 | scope_628 | yes | $67 |
| case_586 | scope_638 | yes | $139 |
| case_600 | scope_1446 | yes | $80 |
| case_604 | scope_644 | no | $150 |
| case_618 | scope_1447 | yes | $95 |
| case_631 | scope_1451 | yes | $80 |
| case_634 | scope_653 | yes | $155 |

### 4. Signed bookings and contribution terms (26 cases, RULES.md #31b)

Terms written as text, read by `skills/evidence/booking_terms.py`: a single indivisible block or a full-budget reservation in the ad limit in force (20 cases), or per-ad contribution stated in the question (6 cases). The questions state the formulas (projected outcomes = floor(price ÷ past spend × past outcomes); net = outcomes × (contribution − incentive) − price), but no sample uses these wordings, so no worked answer confirms the result. Blocks fund the one with the most projected outcomes; reservations fund the highest net only if positive (case_470: both negative, nothing funded). "Basis" gives each option as price → projected outcomes. `decision_metrics_json` keeps the historical values (user decision 2026-12-13); the projection is in the rationale and the trace.

| case | kind | v1.0 | now | unallocated | basis |
|---|---|---|---|---|---|
| case_54 | single block | ad_42 $71, ad_41 $89 | ad_41 $150 | $10 | ad_41 $150 → 11; ad_42 $71 → 7 |
| case_63 | single block | ad_29 $62, ad_28 $83 | ad_28 $131 | $14 | ad_28 $131 → 15; ad_29 $62 → 9 |
| case_197 | single block | ad_75 $69, ad_76 $86 | ad_76 $142 | $13 | ad_75 $69 → 20; ad_76 $142 → 32 |
| case_247 | single block | ad_131 $53, ad_132 $67 | ad_132 $107 | $13 | ad_131 $53 → 12; ad_132 $107 → 17 |
| case_307 | single block | ad_41 $75, ad_42 $85 | ad_42 $151 | $9 | ad_41 $75 → 13; ad_42 $151 → 18 |
| case_308 | single block | ad_132 $55, ad_131 $65 | ad_131 $112 | $8 | ad_131 $112 → 12; ad_132 $55 → 8 |
| case_440 | single block | ad_28 $65, ad_29 $80 | ad_29 $138 | $7 | ad_28 $65 → 12; ad_29 $138 → 19 |
| case_477 | single block | ad_13 $57, ad_12 $73 | ad_12 $116 | $14 | ad_12 $116 → 18; ad_13 $57 → 12 |
| case_520 | single block | ad_12 $60, ad_13 $70 | ad_13 $123 | $7 | ad_12 $60 → 8; ad_13 $123 → 13 |
| case_586 | single block | ad_76 $73, ad_75 $82 | ad_75 $139 | $16 | ad_75 $139 → 29; ad_76 $73 → 19 |
| case_59 | reservation | none | ad_101 $135 | $0 | ad_101 $135 → 21, net $46.65; ad_102 $135 → 28, net $26 |
| case_145 | reservation | none | ad_92 $125 | $0 | ad_92 $125 → 18, net $343; ad_93 $125 → 24, net $259 |
| case_245 | reservation | none | ad_33 $150 | $0 | ad_33 $150 → 20, net $45; ad_34 $150 → 24, net $9.6 |
| case_282 | reservation | none | ad_34 $150 | $0 | ad_33 $150 → 32, net $21.2; ad_34 $150 → 25, net $68.75 |
| case_291 | reservation | none | ad_128 $160 | $0 | ad_127 $160 → 46, net $49.3; ad_128 $160 → 36, net $88.4 |
| case_343 | reservation | none | ad_82 $160 | $0 | ad_81 $160 → 41, net $57.3; ad_82 $160 → 29, net $89.4 |
| case_346 | reservation | none | ad_93 $125 | $0 | ad_92 $125 → 28, net $289.4; ad_93 $125 → 21, net $396.85 |
| case_470 | reservation | none | none | $135 | ad_101 $135 → 19, net -$35.25; ad_102 $135 → 14, net -$44 |
| case_518 | reservation | none | ad_127 $160 | $0 | ad_127 $160 → 31, net $70.95; ad_128 $160 → 39, net $50.6 |
| case_626 | reservation | none | ad_81 $160 | $0 | ad_81 $160 → 26, net $109.1; ad_82 $160 → 34, net $27 |
| case_36 | question terms | none | ad_09 $125 | $0 | ad_09 $22/unit, ad_11 $25/unit (question, effective 2026-12-15) |
| case_44 | question terms | none | ad_50 $125 | $0 | ad_50 $22/unit, ad_51 $25/unit (question, effective 2026-12-15) |
| case_158 | question terms | none | ad_123 $155 | $0 | ad_123 $22/unit, ad_124 $25/unit (question, effective 2026-06-16) |
| case_296 | question terms | none | ad_124 $155 | $0 | ad_123 $18/unit, ad_124 $25/unit (question, effective 2026-06-16) |
| case_532 | question terms | none | ad_11 $125 | $0 | ad_09 $18/unit, ad_11 $25/unit (question, effective 2026-12-15) |
| case_569 | question terms | none | ad_51 $125 | $0 | ad_50 $18/unit, ad_51 $25/unit (question, effective 2026-12-15) |
