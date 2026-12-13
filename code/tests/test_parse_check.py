"""Parser checks offline, no model calls, $0 (PLAN.md §3 step 6).

Run:  python code/tests/test_parse_check.py
Run after changing skills/parse_request/instructions.md, schema.py or skill.py.

1. Schema: every object has all fields required and no extras (structured outputs).
2. Rule texts: the step 6 rules are in instructions.md (rule 4 clause, rule 5
   sentence, rule 10 rewrite). This checks that the text is there, not that the
   model follows it: that is test_intent.py --live (step 8).
3. check() on made-up Intents for the sample closures c04 (Boston), c19
   (Chicago), c23 (Los Angeles) and c35 (narrower closure):
   - a closure missing some of its region's scopes is flagged
     parse_closure_incomplete and kept exactly as given (never widened)
   - a complete closure passes with no issue and no decision
   - a closed region is kept out of markets_to_book (parse_closed_market)
   - a closure whose quote is not in the question is dropped (parse_unquoted)
   - a narrower closure keeps region null and scope_ids []
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from core.trace import CaseTrace  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402
from skills.evidence import skill as evidence  # noqa: E402
from skills.parse_request import skill as parser  # noqa: E402
from skills.parse_request.schema import Closure, Intent, TestPricing  # noqa: E402

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def intent(**kw) -> Intent:
    base = dict(summary="x", markets_to_book=[], closures=[], min_confirmed_outcomes=None,
                test_pricing=None, result_deadline=None, conditions=[], asks=[], missing_evidence=[])
    base.update(kw)
    return Intent(**base)


def codes(items: list[dict]) -> list[str]:
    return [i["code"] for i in items]


# (case, closed region, every scope in it, eligible or not)
CLOSURES = [
    ("case_04", "Boston", ["scope_04", "scope_103"]),
    ("case_19", "Chicago", ["scope_28", "scope_72"]),
    ("case_23", "Los Angeles", ["scope_79"]),
]


def main() -> int:
    # 1. schema
    schema = Intent.model_json_schema()
    for obj in [schema, *schema.get("$defs", {}).values()]:
        if obj.get("type") != "object":
            continue
        name = obj.get("title")
        check(set(obj.get("required", [])) == set(obj["properties"]), f"schema {name}: a field is not required")
        check(obj.get("additionalProperties") is False, f"schema {name}: extras allowed")

    # 2. rule texts
    ins = flat(parser.INSTRUCTIONS)
    for label, text in [
        ("rule 4 clause", "`scope_ids` lists every scope in the closed region, eligible or not."),
        ("rule 5 sentence", "A per-arm amount the question says is required, a minimum, or \"at least\" → min_media_per_arm_usd."),
        ("rule 5 sentence", "An amount it says a test costs or can be reserved at → media_per_arm_usd."),
        ("rule 10 booking verb", "asks you to book, fund, allocate, commit, reserve or fill something there."),
        ("rule 10 short form", "A short form of exactly one listed region counts as that region"),
        ("rule 10 exclusions", "background, blockers or accounting."),
        ("rule 10 plain words (step 7 ruling B)",
         "Plain words for placing money count the same way (buy, split, renew, take the balance, a rollout, funding for a slot)"),
        ("rule 10 describing regions (step 7 ruling A)",
         "A region that only describes the evidence, a team, a reviewer or a buyer"),
        ("rule 10 empty", "(\"both markets\", \"each approved market\", \"commit now\"), use []."),
        ("rule 10 per region (step 8)", "Check this for each region on its own:"),
        ("rule 10 never from the list (step 8)", "Never take a region from the scope list that the question does not write."),
    ]:
        check(text in ins, f"instructions.md: {label} missing: {text!r}")

    # 3. check() on made-up Intents
    store = DataStore()
    reqs = {r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "sample_marketing_requests.csv")}

    for cid, region, full in CLOSURES:
        req = reqs[cid]
        pack = evidence.run(req, store, CaseTrace(cid))
        listed = [s.scope_id for s in pack.scopes if s.region == region]
        check(listed == full, f"{cid}: scopes in {region!r} are {listed}, test expects {full}")
        quote = parser._sentences(req.question)[0]   # any real sentence; quote checks are tested below

        # partial list: flagged, kept as given
        tr = CaseTrace(cid)
        out = parser.check(intent(closures=[Closure(quote=quote, region=region, scope_ids=full[:1], ad_ids=[])]), pack, tr)
        want_flag = len(full) > 1
        check(out.closures[0].scope_ids == full[:1], f"{cid}: partial closure changed to {out.closures[0].scope_ids}")
        check(("parse_closure_incomplete" in codes(tr.issues)) == want_flag,
              f"{cid}: parse_closure_incomplete expected={want_flag}, issues {tr.issues}")
        check(not tr.decisions, f"{cid}: partial closure made decisions {tr.decisions}")

        # empty list with a region: flagged, kept empty
        tr = CaseTrace(cid)
        out = parser.check(intent(closures=[Closure(quote=quote, region=region, scope_ids=[], ad_ids=[])]), pack, tr)
        check(out.closures[0].scope_ids == [] and "parse_closure_incomplete" in codes(tr.issues),
              f"{cid}: empty scope_ids not flagged or changed: {out.closures[0].scope_ids}, {tr.issues}")

        # complete list: clean
        tr = CaseTrace(cid)
        out = parser.check(intent(closures=[Closure(quote=quote, region=region, scope_ids=list(full), ad_ids=[])]), pack, tr)
        check(out.closures[0].scope_ids == full and not tr.issues and not tr.decisions,
              f"{cid}: complete closure not clean: {out.closures[0].scope_ids}, {tr.issues}, {tr.decisions}")

        # closed region also in markets_to_book: kept in closures only
        tr = CaseTrace(cid)
        out = parser.check(intent(markets_to_book=[region],
                                  closures=[Closure(quote=quote, region=region, scope_ids=list(full), ad_ids=[])]), pack, tr)
        check(out.markets_to_book == [] and "parse_closed_market" in codes(tr.issues),
              f"{cid}: closed region in markets_to_book: {out.markets_to_book}, {tr.issues}")

        # quote not in the question: closure dropped
        tr = CaseTrace(cid)
        out = parser.check(intent(closures=[Closure(quote="this sentence is not in the question",
                                                     region=region, scope_ids=list(full), ad_ids=[])]), pack, tr)
        check(out.closures == [] and "parse_unquoted" in codes(tr.issues),
              f"{cid}: unquoted closure kept: {out.closures}, {tr.issues}")

    # narrower closure (c35): region null, scope_ids []
    req = reqs["case_35"]
    pack = evidence.run(req, store, CaseTrace("case_35"))
    tr = CaseTrace("case_35")
    out = parser.check(intent(closures=[Closure(quote=parser._sentences(req.question)[0],
                                                region=None, scope_ids=[], ad_ids=[])]), pack, tr)
    c = out.closures[0] if out.closures else None
    check(c is not None and c.region is None and c.scope_ids == [] and not tr.issues,
          f"case_35: narrower closure changed: {c}, {tr.issues}")

    # markets_to_book must be written in the question (parse_unnamed_market, step 8)
    reqs.update({r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "marketing_requests.csv")})
    for cid, market, kept in [
        ("case_17", "Nashik", False),          # never written: dropped
        ("case_02", "New York City", True),    # short form "New York"
        ("case_513", "Los Angeles", True),     # initials "LA"
        ("case_433", "United States", True),   # initials "US"
        ("case_15", "designated area B", True),  # "area B"
        ("case_14", "US Eastern", True),       # "Eastern"
    ]:
        pack = evidence.run(reqs[cid], store, CaseTrace(cid))
        tr = CaseTrace(cid)
        out = parser.check(intent(markets_to_book=[market]), pack, tr)
        check((out.markets_to_book == [market]) == kept
              and ("parse_unnamed_market" in codes(tr.issues)) == (not kept),
              f"{cid}: market {market!r} kept={out.markets_to_book}, issues {tr.issues}, expected kept={kept}")

    # test pricing re-quote (c637): a real quote that misses the number is widened, not nulled
    req = reqs["case_637"]
    pack = evidence.run(req, store, CaseTrace("case_637"))
    tp = dict(media_per_arm_usd=None, min_media_per_arm_usd=25.0, one_time_fees_usd=[], arms=2,
              price_in_missing_source=False)
    for quote, want in [("two-arm verification-message test", 25.0),   # real, misses $25: widened
                        ("$25-per-arm minimum", 25.0),                 # real, holds $25: untouched
                        ("a test at $25 per arm", 25.0)]:              # not real, $25 written: re-quoted
        tr = CaseTrace("case_637")
        out = parser.check(intent(test_pricing=TestPricing(quote=quote, **tp)), pack, tr)
        got = out.test_pricing
        check(got is not None and got.min_media_per_arm_usd == want and "$25-per-arm" in got.quote
              and "parse_unstated_number" not in codes(tr.issues),
              f"case_637: quote {quote!r} -> {got}, issues {tr.issues}")
        if quote == "two-arm verification-message test" and got:
            check(quote in got.quote, f"case_637: widened quote lost the model's words: {got.quote!r}")
    tr = CaseTrace("case_637")   # a price written nowhere is still nulled
    out = parser.check(intent(test_pricing=TestPricing(quote="two-arm verification-message test",
                                                       **{**tp, "min_media_per_arm_usd": 40.0})), pack, tr)
    check(out.test_pricing is not None and out.test_pricing.min_media_per_arm_usd is None
          and "parse_unstated_number" in codes(tr.issues),
          f"case_637: unwritten $40 kept: {out.test_pricing}, {tr.issues}")

    if failures:
        print(f"FAIL: {len(failures)} problem(s)")
        for f in failures:
            print("  -", f)
        return 1
    print("PASS: schema strict, step 6 rule texts present, check() closures on c04, c19, c23, c35, market naming on 6 cases, "
          "test-pricing re-quote on c637")
    return 0


if __name__ == "__main__":
    sys.exit(main())
