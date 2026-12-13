"""Signed bookings and contribution terms (RULES.md #31b, PLAN.md §3 step 5).

Run:  python code/tests/test_booking_terms.py

1. Four graded cases end to end: a single block (case_54), a reservation
   (case_59), a reservation case where both nets are negative (case_470) and
   contribution terms stated in the question (case_36).
2. The reader uses only the ad limit in force: a superseded provisional quote
   and a revision reported after as_of are ignored.
3. The validator catches a split block, a negative-net reservation and a
   question whose terms the reader cannot parse.
"""
from __future__ import annotations

import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from core.pipeline import run_case  # noqa: E402
from core.trace import CaseTrace  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402
from skills.evidence import skill as evidence  # noqa: E402
from skills.metrics_allocation import skill as metrics_allocation  # noqa: E402
from skills.validate import skill as validator  # noqa: E402

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)


def allocs(row) -> list[tuple[str, float]]:
    return [(a["ad_variant_id"], a["allocation_usd"]) for a in row.allocations]


def issue_codes(row, req, store) -> set[str]:
    """Validate a hand-made row against the case's real evidence and metrics."""
    trace = CaseTrace(req.case_id)
    pack = evidence.run(req, store, trace)
    metrics = metrics_allocation.compute_metrics(pack, trace)
    return {i.code for i in validator.validate(row, pack, metrics, trace)}


def line(ad_id: str, scope_id: str, usd: float) -> dict:
    return {"ad_variant_id": ad_id, "scope": {"scope_id": scope_id}, "allocation_usd": usd}


def main() -> int:
    store = DataStore()
    reqs = {r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "marketing_requests.csv")}

    # 1. end to end
    expected = {
        "case_54": ([("ad_41", 150)], 10),   # block: 11 projected outcomes beat 7
        "case_59": ([("ad_101", 135)], 0),   # reservation: net $46.65 beats $26
        "case_470": ([], 135),               # both nets negative: leave it unallocated
        "case_36": ([("ad_09", 125)], 0),    # $22 and $25 per unit from the question
    }
    rows = {}
    for cid, (want, unallocated) in expected.items():
        row, trace = run_case(reqs[cid], store)
        rows[cid] = row
        check(allocs(row) == want, f"{cid}: allocations {allocs(row)} != {want}")
        check(float(row.unallocated_budget_usd) == unallocated,
              f"{cid}: unallocated {row.unallocated_budget_usd} != {unallocated}")
        check(not trace.issues, f"{cid}: unexpected issues {trace.issues}")

    # 2. only the ad limit in force is read
    pack = evidence.run(reqs["case_54"], store, CaseTrace("case_54"))
    b = {x.ad_id: x for x in pack.bookings}
    check("ad_41" in b and b["ad_41"].limit_id == "ad-limit_713" and b["ad_41"].price_usd == 150,
          "case_54: ad_41 should use the signed $150 block (ad-limit_713), not the provisional $156 quote")
    pack = evidence.run(reqs["case_59"], store, CaseTrace("case_59"))
    b = {x.ad_id: x for x in pack.bookings}
    check("ad_101" in b and b["ad_101"].limit_id == "ad-limit_737" and b["ad_101"].contribution_usd == 9.2,
          "case_59: ad_101 should use $9.20 (ad-limit_737), not the revision reported after as_of")

    # 3. validator
    split = rows["case_54"].model_copy(update={
        "allocations": [line("ad_41", "scope_336", 75), line("ad_42", "scope_336", 75)],
        "unallocated_budget_usd": 10})
    check("booking_split" in issue_codes(split, reqs["case_54"], store), "split block not caught")
    negative = rows["case_470"].model_copy(update={
        "allocations": [line("ad_101", "scope_564", 135)], "unallocated_budget_usd": 0})
    check("booking_net_not_positive" in issue_codes(negative, reqs["case_470"], store),
          "negative-net reservation not caught")
    reworded = reqs["case_36"].model_copy(update={
        "question": reqs["case_36"].question.replace("published and effective on", "dated")})
    _, trace = run_case(reworded, store)
    check(any(i["code"] == "terms_unparsed" for i in trace.issues), "reworded contribution terms not caught")

    if failures:
        print(f"FAIL: {len(failures)} check(s)")
        for f in failures:
            print("  -", f)
        return 1
    print("PASS: booking and contribution terms (4 cases, as_of handling, 3 validator checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
