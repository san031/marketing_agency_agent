"""Compare v1.0's numbers with the worked sample plans.

Run:  python code/tests/test_samples.py [--verbose] [--llm]

  --llm   v1.1: run the Parser on each sample from the saved answers in
          code/tests/.intent_cache (written by test_intent.py --live). No model
          call is ever made, $0. A case without a saved answer falls back to
          v1.0 (no Intent) and is listed as NOT CACHED.

For each of the 37 sample cases it checks:
  * allocations      the same (ad, scope, amount) lines
  * unallocated      the same unallocated amount
  * metrics          for every (ad, scope) in the sample: same primary
                     value/status and secondary value/status/meets_limit
Text fields are not compared (they come from the model from v1.1 on).
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from core.pipeline import LLMContext, run_case  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402

TOL = 0.011


def _close(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= TOL


def _alloc_set(items) -> set:
    return {(a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2)) for a in items}


def compare_case(expected: dict, got) -> dict:
    diffs: dict[str, list[str]] = {"allocations": [], "unallocated": [], "metrics": []}
    exp_alloc = _alloc_set(json.loads(expected["allocations_json"]))
    got_alloc = _alloc_set(got.allocations)
    if exp_alloc != got_alloc:
        diffs["allocations"].append(f"expected {sorted(exp_alloc)} got {sorted(got_alloc)}")
    if not _close(expected["unallocated_budget_usd"], got.unallocated_budget_usd):
        diffs["unallocated"].append(f"expected {expected['unallocated_budget_usd']} got {got.unallocated_budget_usd}")

    got_m = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in got.decision_metrics}
    for m in json.loads(expected["decision_metrics_json"]):
        key = (m["ad_variant_id"], (m.get("scope") or {}).get("scope_id"))
        g = got_m.get(key)
        if g is None:
            diffs["metrics"].append(f"{key}: missing")
            continue
        ep, gp = m.get("primary") or {}, g["primary"]
        if ep.get("status") != gp["status"] or not _close(ep.get("value"), gp["value"]):
            diffs["metrics"].append(f"{key} primary: expected {ep.get('value')}/{ep.get('status')} got {gp['value']}/{gp['status']}")
        es, gs = m.get("secondary") or {}, g["secondary"]
        if es and (es.get("status") != gs["status"] or not _close(es.get("value"), gs["value"])
                   or es.get("meets_limit") != gs["meets_limit"]):
            diffs["metrics"].append(
                f"{key} secondary: expected {es.get('value')}/{es.get('status')}/{es.get('meets_limit')} "
                f"got {gs['value']}/{gs['status']}/{gs['meets_limit']}")
    return diffs


def main() -> int:
    verbose = "--verbose" in sys.argv
    llm = None
    if "--llm" in sys.argv:
        from core.config import load_config
        from core.llm import UsageMeter
        from core.llm.cache import CachedAnswers
        config = load_config()
        llm = LLMContext(client=CachedAnswers(CODE_DIR / "tests" / ".intent_cache"),
                         meter=UsageMeter(config), config=config)
        st = config.stage("parse")
        print(f"--llm: saved Parser answers for {st.model} effort={st.effort} (no calls)")
    not_cached, intent_issues = [], []
    store = DataStore()
    requests = {r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "sample_marketing_requests.csv")}
    with open(DEFAULT_DATASET / "sample_output.csv", encoding="utf-8", newline="") as f:
        expected = {r["case_id"]: r for r in csv.DictReader(f)}

    totals = {"allocations": 0, "unallocated": 0, "metrics": 0}
    full = 0
    for cid, exp in expected.items():
        row, trace = run_case(requests[cid], store, llm)
        if llm:
            if any(i["code"] == "llm_fallback" for i in trace.issues):
                not_cached.append(cid)
            intent_issues += [f"{cid}: {i['code']}: {i['detail']}" for i in trace.issues
                              if i["code"] in ("closed_in_question", "below_min_outcomes")]
            applied = [d["detail"] for d in trace.decisions
                       if d["code"] in ("scope_closed", "ad_closed")
                       or (d["code"] == "pair_not_fundable" and "below_min_outcomes" in d["detail"])]
            if applied and verbose:
                print(f"      intent applied: {applied}")
        diffs = compare_case(exp, row)
        ok = {k: not v for k, v in diffs.items()}
        for k in totals:
            totals[k] += ok[k]
        full += all(ok.values())
        mark = "PASS" if all(ok.values()) else "FAIL"
        print(f"{mark} {cid}  alloc={'ok' if ok['allocations'] else 'x'} "
              f"unalloc={'ok' if ok['unallocated'] else 'x'} metrics={'ok' if ok['metrics'] else 'x'}")
        if verbose:
            for k, v in diffs.items():
                for line in v:
                    print(f"      {k}: {line}")
    n = len(expected)
    print(f"\n{full}/{n} cases match fully | allocations {totals['allocations']}/{n} | "
          f"unallocated {totals['unallocated']}/{n} | metrics {totals['metrics']}/{n}")
    if llm:
        print(f"NOT CACHED (ran without an Intent): {len(not_cached)} {not_cached}")
        for i in intent_issues:
            print("  validator:", i)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
