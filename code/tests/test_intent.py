"""Parser answer key (PLAN.md §3 steps 7-8).

Run:
  python code/tests/test_intent.py            offline, $0: checks the key against the data,
                                              and that check() keeps every gold value unchanged
  python code/tests/test_intent.py --cached   compares cached Parser answers only, no calls, $0
  python code/tests/test_intent.py --live     calls the Parser for uncached cases (PAID: get the
                                              user's approval first); answers are cached, so
                                              reruns are free
  --fresh                                     with --live: call even if cached (PAID)
  --cases case_01,case_04                     only these cases
  --gold PATH                                 another key file (default code/tests/gold_intents.json)

Fails on CHECKED_FIELDS (schema.py); prints SHOWN_FIELDS, never fails on them.
A closure flagged parse_closure_incomplete is reported apart from a wrong closure;
both count as failures.
The cache holds the model's raw answer, before check(), so a change to check()
never needs a paid rerun. Cache key = sha256(instructions.md + Intent JSON schema +
stage model + reasoning effort + the case's input), so an edited prompt, schema or
setting never reuses old answers. --fresh calls again even when cached (to measure
run-to-run variance) and overwrites the cache.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from core.trace import CaseTrace  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402
from skills.evidence import skill as evidence  # noqa: E402
from skills.parse_request import skill as parser  # noqa: E402
from skills.parse_request.schema import CHECKED_FIELDS, SHOWN_FIELDS, Intent  # noqa: E402

GOLD = CODE_DIR / "tests" / "gold_intents.json"
CACHE_DIR = CODE_DIR / "tests" / ".intent_cache"   # *.json there stays gitignored


# ---------------------------------------------------------------- normal form
def norm(field: str, value):
    """Comparable form of one checked field. Order of lists never matters."""
    if field == "markets_to_book":
        return sorted(value)
    if field == "closures":
        return sorted((c["region"] or "", sorted(c["scope_ids"]), sorted(c["ad_ids"])) for c in value)
    if field == "min_confirmed_outcomes":
        return value
    if field == "test_pricing":
        if value is None:
            return None
        return (value["media_per_arm_usd"], value["min_media_per_arm_usd"],
                sorted(value["one_time_fees_usd"]), value["price_in_missing_source"])
    if field == "result_deadline":
        return None if value is None else value["date"]
    raise KeyError(field)


def gold_as_intent(g: dict, question: str) -> Intent:
    """The gold answer as a model answer, every quote = the whole question."""
    tp = g["test_pricing"]
    return Intent(
        summary="gold", markets_to_book=g["markets_to_book"],
        closures=[{"quote": question, **c} for c in g["closures"]],
        min_confirmed_outcomes=g["min_confirmed_outcomes"],
        test_pricing=None if tp is None else {"quote": question, "arms": None, **tp},
        result_deadline=None if g["result_deadline"] is None else {"quote": question, **g["result_deadline"]},
        conditions=[], asks=[], missing_evidence=[])


# ---------------------------------------------------------------- offline
def offline(cases: dict, packs: dict) -> list[str]:
    bad = []
    for cid, g in cases.items():
        pack = packs[cid]
        q = pack.request.question
        regions = {s.region for s in pack.scopes if s.region}
        for m in g["markets_to_book"]:
            if m not in regions:
                bad.append(f"{cid}: market {m!r} not in the scope list")
        for c in g["closures"]:
            full = sorted(s.scope_id for s in pack.scopes if c["region"] and s.region == c["region"])
            if sorted(c["scope_ids"]) != full:
                bad.append(f"{cid}: closure {c['region']!r} scope_ids {c['scope_ids']} != all its scopes {full}")
        tr = CaseTrace(cid)
        out = parser.check(gold_as_intent(g, q), pack, tr)
        for f in CHECKED_FIELDS:
            got = norm(f, json.loads(out.model_dump_json())[f])
            if got != norm(f, g[f]):
                bad.append(f"{cid}: check() changes gold {f}: {norm(f, g[f])} -> {got}")
        if tr.issues or tr.decisions:
            bad.append(f"{cid}: check() on gold raised {tr.issues + tr.decisions}")
        rd = g["result_deadline"]
        if rd and not parser._date_written(date.fromisoformat(rd["date"]), q):
            bad.append(f"{cid}: date {rd['date']} not written in the question")
    return bad


# ---------------------------------------------------------------- cached / live
def cache_path(cid: str, pack, model: str) -> Path:
    h = hashlib.sha256("\x00".join([parser.INSTRUCTIONS, json.dumps(Intent.model_json_schema(), sort_keys=True),
                                    model, parser.build_input(pack)]).encode("utf-8")).hexdigest()[:16]
    return CACHE_DIR / f"{cid}-{h}.json"


def compare(cases: dict, packs: dict, live: bool, fresh: bool = False) -> int:
    from core.config import load_config, load_env
    config = load_config()
    st = config.stage("parse")
    model = st.model
    cache_model = f"{st.model}|effort={st.effort}"
    client = meter = None
    if live:
        from core.llm import UsageMeter, make_client
        loaded = load_env()
        print(f"live: model {model}, effort {st.effort}, fresh {fresh}; env names loaded: {loaded}; max_run_usd {config.max_run_usd}")
        client, meter = make_client(), UsageMeter(config)
    CACHE_DIR.mkdir(exist_ok=True)

    wrong, incomplete, missing, fallback = [], [], [], []
    for cid, g in cases.items():
        pack = packs[cid]
        path = cache_path(cid, pack, cache_model)
        if path.exists() and not (live and fresh):
            raw = Intent.model_validate_json(json.loads(path.read_text(encoding="utf-8"))["raw"])
        elif not live:
            missing.append(cid)
            continue
        else:
            from core.llm import call_stage
            tr = CaseTrace(cid)
            raw = call_stage(client=client, meter=meter, config=config, stage="parse",
                             instructions=parser.INSTRUCTIONS, input=parser.build_input(pack),
                             schema=Intent, trace=tr, cache_key=parser.CACHE_KEY)
            if raw is None:
                fallback.append(f"{cid}: {tr.issues}")
                continue
            path.write_text(json.dumps({"case_id": cid, "model": model, "effort": st.effort, "raw": raw.model_dump_json(),
                                        "llm_calls": tr.llm_calls}, ensure_ascii=False, indent=1),
                            encoding="utf-8", newline="\n")
        tr = CaseTrace(cid)
        got = json.loads(parser.check(raw, pack, tr).model_dump_json())
        flagged = "parse_closure_incomplete" in [i["code"] for i in tr.issues]
        print(f"\n== {cid}" + (f"  [ruling {g['ruling']}]" if g.get("ruling") else ""))
        for f in CHECKED_FIELDS:
            a, b = norm(f, got[f]), norm(f, g[f])
            if a != b:
                (incomplete if f == "closures" and flagged else wrong).append(f"{cid}.{f}: got {a}, want {b}")
                print(f"  FAIL {f}: got {a}, want {b}")
        for f in SHOWN_FIELDS:
            print(f"  {f}: {got[f]}")
        if tr.issues:
            print(f"  issues: {[i['code'] for i in tr.issues]}")
        if tr.decisions:
            print(f"  repairs: {[d['detail'] for d in tr.decisions]}")

    print("\n" + "=" * 60)
    if meter:
        t = meter.summary()["total"]
        print(f"usage: {t['calls']} calls, {t['input_tokens']} in ({t['cached_tokens']} cached), "
              f"{t['output_tokens']} out, ${t['cost_usd']:.4f}")
    for label, items in [("WRONG", wrong), ("INCOMPLETE CLOSURE (parse_closure_incomplete)", incomplete),
                         ("FELL BACK (no Intent)", fallback), ("NOT CACHED (run --live)", missing)]:
        if items:
            print(f"{label}: {len(items)}")
            for i in items:
                print("  -", i)
    checked = len(cases) - len(missing) - len(fallback)
    print(f"{checked - len({w.split('.')[0] for w in wrong + incomplete})}/{checked} checked cases fully right")
    return 1 if (wrong or incomplete or fallback or missing) else 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--cached", action="store_true")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--cases")
    ap.add_argument("--gold", type=Path, default=GOLD)
    a = ap.parse_args()

    cases = json.loads(a.gold.read_text(encoding="utf-8"))["cases"]
    if a.cases:
        want = a.cases.split(",")
        cases = {c: cases[c] for c in want}
    store = DataStore()
    reqs = {}
    for f in ("sample_marketing_requests.csv", "marketing_requests.csv"):
        reqs.update({r.case_id: r for r in store.load_requests(DEFAULT_DATASET / f)})
    packs = {cid: evidence.run(reqs[cid], store, CaseTrace(cid)) for cid in cases}

    if a.live or a.cached:
        return compare(cases, packs, live=a.live, fresh=a.fresh)
    bad = offline(cases, packs)
    if bad:
        print(f"FAIL: {len(bad)} problem(s) in the answer key")
        for b in bad:
            print("  -", b)
        return 1
    print(f"PASS: answer key consistent on {len(cases)} cases (data, quotes, numbers, dates, check() round-trip)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
