"""Compare v1.0's numbers with the worked sample plans.

Run:  python code/tests/test_samples.py [--verbose] [--llm [--live]]

  --llm   v1.1: run the Parser and the Composer on each sample from the saved
          answers in code/tests/.intent_cache. No model call is made, $0. A
          stage without a saved answer falls back (Parser: no Intent; Composer:
          template text) and is listed as NOT CACHED.
  --live  with --llm, PAID (user's approval first): a missing answer is sent to
          the model and saved, so the next --llm run is free.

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
        live = None
        if "--live" in sys.argv:
            from core.config import load_env
            from core.llm import make_client
            print(f"--live: PAID calls for missing answers (env names loaded: {load_env() or 'none'}; "
                  f"max_run_usd ${config.max_run_usd:g})")
            live = make_client()
        llm = LLMContext(client=CachedAnswers(CODE_DIR / "tests" / ".intent_cache", record=live),
                         meter=UsageMeter(config), config=config)
        for name in ("parse", "compose"):
            st = config.stage(name)
            print(f"--llm: {name} answers for {st.model} effort={st.effort}" + ("" if live else " (saved only, no calls)"))
    not_cached, intent_issues = {"parse": [], "compose": []}, []
    compose_counts = {"model_rationale": 0, "creative_recommendations": 0, "proposed_tests": 0, "dropped": 0}
    shape = {"creative": [], "proposed": [], "cost": []}   # cases where the composer differs from the sample
    store = DataStore()
    requests = {r.case_id: r for r in store.load_requests(DEFAULT_DATASET / "sample_marketing_requests.csv")}
    with open(DEFAULT_DATASET / "sample_output.csv", encoding="utf-8", newline="") as f:
        expected = {r["case_id"]: r for r in csv.DictReader(f)}

    totals = {"allocations": 0, "unallocated": 0, "metrics": 0}
    full = 0
    for cid, exp in expected.items():
        row, trace = run_case(requests[cid], store, llm)
        if llm:
            for stage in not_cached:
                if any(i["code"] == "llm_fallback" and i["detail"].startswith(f"{stage}:") for i in trace.issues):
                    not_cached[stage].append(cid)
            cm = next((s.get("summary", {}) for s in trace.stages if s["stage"] == "compose_model"), {})
            compose_counts["model_rationale"] += cm.get("rationale") == "model"
            for k in ("creative_recommendations", "proposed_tests", "dropped"):
                compose_counts[k] += cm.get(k, 0)
            exp_cr = len(json.loads(exp["creative_recommendations_json"])) > 0
            exp_pt = [c for c in json.loads(exp["comparisons_json"]) if c.get("status") == "proposed"]
            got_pt = [c for c in row.comparisons if c.get("status") == "proposed"]
            if exp_cr != (len(row.creative_recommendations) > 0):
                shape["creative"].append(f"{cid} (sample {'has' if exp_cr else 'has none'})")
            if bool(exp_pt) != bool(got_pt):
                shape["proposed"].append(f"{cid} (sample {'has' if exp_pt else 'has none'})")
            for key in ("estimated_cost_usd", "available_for_test_usd", "fits_budget"):
                e = exp_pt[0].get(key) if exp_pt else None
                g = got_pt[0].get(key) if got_pt else None
                if e is not None and e != g:
                    shape["cost"].append(f"{cid}.{key}: sample {e}, got {g}")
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
        for stage, ids in not_cached.items():
            print(f"NOT CACHED {stage}: {len(ids)} {ids}")
        print(f"composer: {compose_counts}")
        print(f"creative recommendation present/absent as in the sample: {len(expected) - len(shape['creative'])}/{len(expected)} {shape['creative']}")
        print(f"proposed test present/absent as in the sample: {len(expected) - len(shape['proposed'])}/{len(expected)} {shape['proposed']}")
        print(f"test cost fields that differ from the sample: {shape['cost'] or 'none'}")
        t = llm.meter.summary()["total"]
        if t.get("cost_usd"):
            print(f"usage: {t['calls']} calls, {t['input_tokens']} in ({t['cached_tokens']} cached), "
                  f"{t['output_tokens']} out, ${t['cost_usd']:.4f}")
        for i in intent_issues:
            print("  validator:", i)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
