"""Entry point: python code/main.py  ->  output.csv at the repository root.

By default the Parser model reads every question (PAID: about $0.0005 a case
with gpt-6-luna at medium effort; the run stops making calls at max_run_usd).

Options:
  --requests PATH   requests CSV (default: dataset/marketing_requests.csv)
  --out PATH        output CSV   (default: output.csv at the repository root)
  --traces PATH     trace folder (default: code/traces)
  --no-llm          no model calls: the v1.0 pipeline, $0
  --cases IDS       only these case IDs, comma-separated (e.g. case_01,case_04)
  --limit N         only the first N requests (after --cases)
  --workers N       cases in parallel (default: [run] concurrency in config.toml)
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CODE_DIR))

from core.config import load_config, load_env  # noqa: E402
from core.csv_writer import write_csv  # noqa: E402
from core.pipeline import LLMContext, run_case  # noqa: E402
from core.trace import write_manifest  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402

REPO_ROOT = CODE_DIR.parent
VERSION = "v1.1"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--requests", type=Path, default=DEFAULT_DATASET / "marketing_requests.csv")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "output.csv")
    ap.add_argument("--traces", type=Path, default=CODE_DIR / "traces")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--cases", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=0)
    args = ap.parse_args(argv)

    store = DataStore()
    requests = store.load_requests(args.requests)
    if args.cases:
        wanted = [c.strip() for c in args.cases.split(",") if c.strip()]
        unknown = sorted(set(wanted) - {r.case_id for r in requests})
        if unknown:
            print(f"unknown case IDs: {unknown}", file=sys.stderr)
            return 2
        requests = [r for r in requests if r.case_id in set(wanted)]
    if args.limit:
        requests = requests[:args.limit]

    config = load_config()
    llm = None
    if not args.no_llm:
        from core.llm import UsageMeter, make_client
        loaded = load_env()   # names only; values are never printed
        print(f"{VERSION}: model calls on (env names loaded: {loaded or 'none'}; "
              f"max_run_usd ${config.max_run_usd:g})")
        llm = LLMContext(client=make_client(), meter=UsageMeter(config), config=config)
    workers = args.workers or (1 if llm is None else config.concurrency)

    # Each case is independent; the store is read-only after loading and the
    # meter is thread-safe. map() keeps request order, so output.csv is ordered.
    with ThreadPoolExecutor(max_workers=max(workers, 1)) as pool:
        results = list(pool.map(lambda r: run_case(r, store, llm), requests))

    rows, issue_counts = [], Counter()
    for row, trace in results:
        trace.write(args.traces)
        issue_counts.update(i["code"] for i in trace.issues)
        rows.append(row)
    write_csv(rows, args.out)

    usage = llm.meter.summary() if llm else {"max_run_usd": config.max_run_usd, "by_model": {}, "total": {}}
    stages = ({name: {"model": s.model, "effort": s.effort, "escalate_to": s.escalate_to}
               for name, s in config.stages.items()} if llm else {})
    write_manifest(args.traces, version=VERSION, requests=str(args.requests), output=str(args.out),
                   cases=len(rows), llm=llm is not None, workers=workers, stages=stages,
                   issues=dict(issue_counts), usage=usage)
    print(f"{VERSION}: wrote {len(rows)} rows to {args.out}")
    print(f"traces in {args.traces}; issues: {dict(issue_counts) or 'none'}")
    if llm:
        t = usage["total"]
        print(f"model usage: {t['calls']} calls ({t['failed_calls']} failed), {t['input_tokens']} input tokens "
              f"({t['cached_tokens']} cached), {t['output_tokens']} output tokens, ${t['cost_usd']:.4f}")
        for model, m in usage["by_model"].items():
            print(f"  {model}: {m['calls']} calls, {m['input_tokens']} in, {m['output_tokens']} out, "
                  f"${m['cost_usd']:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
