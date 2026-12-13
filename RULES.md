# Business rules checklist

Sources: PS = `problem_statement.md`, RM = `README.md`, SUB = `SUBMISSION.md`, OJ = `dataset/output_json.md`, AG = `AGENTS.md`, c01/c02 = sample case_01/case_02 in `dataset/sample_output.csv`.

Guards: `[guard: X]` names the check that fails if the rule breaks. validator = `code/skills/validate/skill.py` (issue code given), samples = `code/tests/test_samples.py`, asof = `code/tests/test_store_asof.py`, writer = `code/core/csv_writer.py`. Rules without a guard are checked by hand or not yet built.

## A. Documented rules

**Cutoff and inputs**
1. [ ] One plan per row of `marketing_requests.csv`: `case_id` → scopes → deliveries; `campaign_id` → brief. [PS Input] [guard: asof (scope from another case)]
2. [ ] Join deliveries to ads on `ad_id`; `ad_source` separates campaign from peer ads; match each ad to its own reports by delivery ID. [PS What you can compare] [guard: asof (case_01 ads split)]
3. [ ] Use only evidence available by `as_of`; a report dated on the cutoff counts. c01 (cutoff Jun 5): Seattle text `secondary-report_04` (reported Jun 5, numerator null, settles Jun 8) is used as pending, cited and not funded; its settled follow-up `secondary-report_05` (reported Jun 8, 0/28) is cut. [PS A/B section; RM Evaluation] [guard: asof]
4. [ ] A proposed test is for later: it never changes today's allocation, and its cost is not subtracted from `unallocated_budget_usd`. [PS A/B section]

**Eligibility, caps and limits**
5. [ ] Fund only eligible scopes (markets, audiences, channels), judged by `case_scopes`, not the city name. c02: Chicago 18–24 (`scope_35`) is ineligible; Chicago 18+ (`scope_40`) is funded. [RM Evaluation; AG Checks; PS Files] [guard: validator scope_ineligible]
6. [ ] Respect the scope cap (`max_spend_usd`). c02: two scopes capped at $77 each. [PS Files] [guard: validator scope_cap_exceeded]
7. [ ] Respect ad-specific limits as well. c01: `ad-limit_01` holds Boston text to $55, under the $70 scope cap. [PS Files] [guard: validator ad_limit_exceeded]
8. [ ] For language comparisons, check both the copy language and the audience language setting. [PS A/B section]
9. [ ] Use peer results as a benchmark only when the goal, audience and measurement window are comparable. [PS Creatives and peer ads]

**Metrics**
10. [ ] Optimize the primary metric on the client's qualifying outcome (`success_event`). Funnel counts are not outcomes. [PS What you can compare] [guard: samples]
11. [ ] Never fund a placement that fails the secondary limit. c01: Boston video, $6 per order but 12% uninstalls against a 10% limit, isn't funded. [PS; RM Evaluation] [guard: validator pair_not_fundable]
12. [ ] Use `null` for a pending value and `0` for a measured zero; a pending result can't support spend today. [RM Output; OJ; SUB] [guard: samples; validator pair_not_fundable]

**Budget and rationale**
13. [ ] Allocations + unallocated = budget. c01: 180 − (55 + 110) = 15. c02: 171 − 154 = 17. [RM Evaluation] [guard: validator budget_not_reconciled]
14. [ ] Leave unsupported spend unallocated. The brief rationale covers the goal, budget, secondary limit and what would change the plan; add forecast or feasibility fields when asked. [PS opening; PS Required Output]

**Comparisons**
15. [ ] Credit a creative element only when the comparison isolates it (audience, placement and offer held fixed). [PS A/B section]
15a. [ ] Analyzed finding: for each arm give the primary and secondary result, which arms met the limit and which are pending, plus spend and outcomes (or the counts behind a rate) when needed to check it; for an arm spanning several deliveries, name them and pool only when the evidence supports it. [OJ comparisons; PS A/B section]
15b. [ ] Proposed test: `decision_rule` names the primary and secondary results that would change the plan. [OJ comparisons; PS A/B section]
16. [ ] When test prices are given: `estimated_cost_usd` (both arms + fees), `available_for_test_usd` (left after rollout), `fits_budget`. [PS; OJ]
17. [ ] When a result date is given: allow delivery + reporting time and add `fits_deadline`. [PS; OJ]

**Creatives and evidence**
18. [ ] Cite the exact timestamp (from the start of the original video), image detail or line of copy when it affects the decision; give the window's start and end when it matters. [PS Creatives]
19. [ ] A new-creative brief covers scene, copy and CTA, and cites the evidence behind it. [PS Creatives]

**Output format**
20. [ ] JSON field shapes, statuses and comparison fields follow `dataset/output_json.md`; every claim cites a `source_id` + `detail`. [OJ; AG Checks]
21. [ ] Exact header; 500 rows; every `case_id` matches the request file. [RM Output; SUB] [guard: writer; output = `code/tests/test_output_csv.py`]
22. [ ] Each `_json` cell is an array of objects (`[]` when empty), compact one-line JSON; `unallocated_budget_usd` is a plain number with whole amounts as `15`, not `15.0`; the file is UTF-8 with LF line endings. [PS Required Output; SUB; all 37 samples] [guard: writer; validator json_not_array_of_objects; output]

## B. Inferred rules (from other samples or decisions, not the documents)

23. [ ] Rank fundable pairs across all scopes by the primary metric (cost per outcome ascending; outcomes per $ or net value per $ descending), then give each the least of scope room, ad-limit room and remaining budget. [samples c01, c02, c12, c16, c26] [guard: samples]
24. [ ] A scope can fund several ads while its cap has room. [c16, c26] [guard: samples]
25. [ ] Net value = outcomes × (value − incentive) − spend. [c12: 16 × 26 − 73 = 343] [guard: samples]
26. [ ] For each delivery, use the latest report on or before `as_of`; a later report replaces an earlier one. [c01] [guard: asof; samples]
27. [ ] An ad limit applies only once it is both reported and effective by `as_of`; the latest effective one wins. [`ad_limits.sqlite`; c01] [guard: asof (limit not in force)]
28. [ ] Spending room for a pair = min(scope cap if present, effective signed ad limit if present, room left in a shared cap stated in the question (#31a), remaining budget). An empty scope cap means no scope-level cap, never $0. [user decision 2026-12-13, replaces the earlier $0 reading] [guard: validator scope_cap_exceeded, ad_limit_exceeded, shared_cap_exceeded] **Checked 2026-12-13:** 0 of the 68 eligible scopes in the 37 sample cases have an empty cap; all 80 empty-cap eligible scopes are in graded cases (73 cases; 18 of them have no ad limit). No worked answer confirms or contradicts the formula, so it is a decision, not a verified rule. If a sample with an empty cap is ever added, `test_samples` compares against its worked answer and fails on a mismatch. Record the 80 scopes in `evaluation.md` as decided without a worked example.
29. [ ] `decision_metrics` lists every campaign ad in every eligible scope; ineligible scopes are left out. [all 37 samples] [guard: samples (no extra entries)]
30. [ ] Peer ads are never funded. [task framing] [guard: validator ad_not_campaign_ad]
31. [ ] Conditions stated only in the question (closed markets, minimum outcomes, account notes) apply to that case. [c04; scored c109, c118]
31a. [ ] A shared cap stated in the question ("The shared cap covers ad_X and ad_Y together… effective on D is $V") limits the named ads together; the latest one effective by `as_of` applies. Read in Python (`skills/evidence/question_caps.py`). [graded c82 and 17 others] [guard: validator shared_cap_exceeded; issue shared_cap_unparsed] **Checked 2026-12-13:** 0 of 37 sample questions mention a shared cap; 18 of 500 graded questions do, and v1.0 overspent 9 of them by $15. No worked answer exists, so record these 18 in `evaluation.md` as decided without a worked example.

31b. [ ] Signed bookings and contribution terms written as text (`skills/evidence/booking_terms.py`, ad limit in force only). (a) "Signed indivisible booking… $X total": fund at most one whole block at exactly $X, the one with the most projected outcomes = floor(X ÷ past spend × past outcomes). (b) "Signed account finance terms… Contribution is $Y per qualifying order": one full reservation; projected outcomes as in (a); net = outcomes × (Y − incentive) − price; fund the highest net only if positive, else leave the budget unallocated. (c) Question "signed contribution terms… $A… for ad_X and $B for ad_Y": per-ad outcome value for net value when the request has none. [graded: 10 block, 10 reservation, 6 question terms; the questions state the formulas] [guard: validator booking_split, booking_net_not_positive, terms_unparsed] **Checked 2026-12-13:** 0 of 37 samples use these wordings; no worked answer exists, so record the 26 cases in `evaluation.md` as decided without a worked example.

## C. Open questions

32. Net value when a request gives an incentive cost but no outcome value (10 scored cases)?
33. How should `remaining_capacity` be turned into dollars? (v1.0 uses capacity × historical cost per outcome.)
34. `max_confirmed_outcomes`: rank by outcome count or outcomes per $? (c03 can't tell; equal spend.)
35. Pool several deliveries of one ad in one scope? Is the pair pending if one delivery is?
36. What makes a peer's measurement window "comparable"?
37. Which report counts when a `measurement_definition` differs from the request's outcome definition? (c06)

## D. Submission and process

38. [ ] `output.csv` comes from a real run: no hand edits, patched rows or post-processing. [SUB Output CSV]
39. [ ] `code.zip` contents, exclusions and the usage report follow SUB Code ZIP and PS Token Usage; build it fresh from `submission-stage/`. [SUB; PS]
40. [ ] `chat_transcript.zip` holds `log.txt` and `agent-trace.zip` at its root; `log.txt` is append-only with the four labels per turn. [SUB; AG Development transcript]
41. [ ] Leave `dataset/` unchanged; complete the AI interview after submitting. [AG; RM]
