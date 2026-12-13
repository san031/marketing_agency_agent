"""Entry point: python code/main.py  ->  output.csv at the repository root.

Options:
  --requests PATH   requests CSV (default: dataset/marketing_requests.csv)
  --out PATH        output CSV   (default: output.csv at the repository root)
  --traces PATH     trace folder (default: code/traces)
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CODE_DIR))

from core.csv_writer import write_csv  # noqa: E402
from core.pipeline import run_case  # noqa: E402
from core.trace import write_manifest  # noqa: E402
from data.store import DEFAULT_DATASET, DataStore  # noqa: E402

REPO_ROOT = CODE_DIR.parent
VERSION = "v1.0"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--requests", type=Path, default=DEFAULT_DATASET / "marketing_requests.csv")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "output.csv")
    ap.add_argument("--traces", type=Path, default=CODE_DIR / "traces")
    args = ap.parse_args(argv)

    store = DataStore()
    requests = store.load_requests(args.requests)
    rows, issue_counts = [], Counter()
    for req in requests:
        row, trace = run_case(req, store)
        trace.write(args.traces)
        issue_counts.update(i["code"] for i in trace.issues)
        rows.append(row)

    write_csv(rows, args.out)
    write_manifest(args.traces, version=VERSION, requests=str(args.requests), output=str(args.out),
                   cases=len(rows), issues=dict(issue_counts), llm_calls=0)
    print(f"{VERSION}: wrote {len(rows)} rows to {args.out}")
    print(f"traces in {args.traces}; issues: {dict(issue_counts) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
