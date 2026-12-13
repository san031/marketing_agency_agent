"""No record dated after as_of may reach a case.

Run:  python code/tests/test_store_asof.py

1. Known facts for case_01 (cutoff 2026-06-05), checked per helper.
2. For every sample and scored request: nothing in the evidence pack is
   dated after as_of, every limit is in effect, and every exclusion really
   is after as_of (or not yet effective).
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from data.store import DEFAULT_DATASET, DataStore  # noqa: E402

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)


def test_case_01_helpers(store: DataStore) -> None:
    as_of = date(2026, 6, 5)
    excluded: list = []
    scopes = store.case_scopes("case_01")
    check({s.scope_id for s in scopes} == {"scope_29", "scope_110"}, "case_01 scopes")

    dls = store.visible_deliveries(scopes, as_of, excluded)
    check({d.delivery_id for d in dls} == {"delivery_01", "delivery_02", "delivery_03", "delivery_04"},
          "case_01 deliveries (all ran by 2026-05-31)")

    secs = store.visible_reports(store.secondaries_by_delivery, dls, as_of, excluded, lambda s: s.report_id)
    ids = {s.report_id for s in secs}
    check("secondary-report_04" in ids, "pending Seattle text report (reported 06-05) is visible")
    check("secondary-report_05" not in ids, "settled Seattle text report (reported 06-08) is cut")
    check(any(e.source_id == "secondary-report_05" and e.reason_code == "after_as_of" for e in excluded),
          "the cut report is recorded as an exclusion")

    limits = store.limits_in_force(scopes, as_of, excluded)
    check([l.limit_id for l in limits] == ["ad-limit_01"], "Boston $55 limit is in force on its effective date")

    ads, peers = store.ads_for(dls)
    check([a.ad_id for a in ads] == ["ad_12", "ad_13"] and peers == [], "case_01 ads split")


def test_all_requests(store: DataStore) -> int:
    n = 0
    for name in ("sample_marketing_requests.csv", "marketing_requests.csv"):
        for req in store.load_requests(DEFAULT_DATASET / name):
            n += 1
            pack = store.evidence_for(req)
            a = req.as_of
            cid = req.case_id
            check(all(d.delivery_date <= a for d in pack.deliveries), f"{cid}: delivery after as_of")
            for kind in ("outcomes", "secondaries", "ab_arms", "video_segments"):
                check(all(r.reported_on <= a for r in getattr(pack, kind)), f"{cid}: {kind} after as_of")
            check(all(l.reported_on <= a and l.effective_on <= a for l in pack.limits), f"{cid}: limit not in force")
            check(all(s.case_id == cid for s in pack.scopes), f"{cid}: scope from another case")
            for e in pack.excluded:
                check(e.reason_code in ("after_as_of", "limit_not_yet_effective"), f"{cid}: odd exclusion {e}")
    return n


def main() -> int:
    store = DataStore()
    test_case_01_helpers(store)
    n = test_all_requests(store)
    if failures:
        print(f"FAIL: {len(failures)} problems")
        for f in failures[:20]:
            print("  ", f)
        return 1
    print(f"PASS: case_01 helper checks and as_of cut on {n} requests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
