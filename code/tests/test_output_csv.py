"""Check a generated output.csv against the request file (SUBMISSION.md, Output CSV).

Run:  python code/tests/test_output_csv.py [--out PATH] [--requests PATH]
      python code/tests/test_output_csv.py --self-test

--self-test checks the checker: it writes deliberately broken copies of the
real output.csv to a temporary folder and confirms each one fails with the
expected problem. The real file is only read, never changed.

Reads the file back from disk and checks:
  * header          exact match with the output contract
  * line endings    LF only, valid UTF-8
  * records         one parsed record per scored request
  * case_id         no duplicates, none missing, none extra
  * _json cells     compact JSON, each an array of objects
  * unallocated     a number; whole amounts written as 15, not 15.0
It never changes the file. Exit code 1 on any problem.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from core.csv_writer import HEADER  # noqa: E402
from data.store import DEFAULT_DATASET  # noqa: E402

REPO_ROOT = CODE_DIR.parent
JSON_COLS = [c for c in HEADER if c.endswith("_json")]


def check(out: Path, requests: Path) -> list[str]:
    problems: list[str] = []
    raw = out.read_bytes()
    if b"\r" in raw:
        problems.append("file contains CR characters (expected LF only)")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return problems + [f"not valid UTF-8: {e}"]

    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    if header != HEADER:
        problems.append(f"header mismatch: {header}")
        return problems
    records = list(reader)

    with open(requests, encoding="utf-8", newline="") as f:
        expected = [r["case_id"] for r in csv.DictReader(f)]

    if len(records) != len(expected):
        problems.append(f"{len(records)} records, expected {len(expected)}")

    seen: dict[str, int] = {}
    for n, rec in enumerate(records, start=2):
        if len(rec) != len(HEADER):
            problems.append(f"record {n}: {len(rec)} fields, expected {len(HEADER)}")
            continue
        row = dict(zip(HEADER, rec))
        cid = row["case_id"]
        seen[cid] = seen.get(cid, 0) + 1
        amount = row["unallocated_budget_usd"]
        try:
            value = float(amount)
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError
            if value.is_integer() and amount != str(int(value)):
                problems.append(f"{cid} unallocated_budget_usd: {amount!r} should be written {int(value)}")
        except ValueError:
            problems.append(f"{cid} unallocated_budget_usd: {amount!r} is not a number")
        for col in JSON_COLS:
            cell = row[col]
            try:
                value = json.loads(cell)
            except json.JSONDecodeError:
                problems.append(f"{cid} {col}: not valid JSON")
                continue
            if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
                problems.append(f"{cid} {col}: not an array of objects")
            if cell != json.dumps(value, ensure_ascii=False, separators=(",", ":")):
                problems.append(f"{cid} {col}: not compact single-line JSON")

    dupes = sorted(c for c, k in seen.items() if k > 1)
    missing = sorted(set(expected) - set(seen))
    extra = sorted(set(seen) - set(expected))
    if dupes:
        problems.append(f"duplicate case_ids: {dupes[:10]}{' ...' if len(dupes) > 10 else ''}")
    if missing:
        problems.append(f"missing case_ids: {missing[:10]}{' ...' if len(missing) > 10 else ''} ({len(missing)})")
    if extra:
        problems.append(f"unexpected case_ids: {extra[:10]}{' ...' if len(extra) > 10 else ''} ({len(extra)})")
    return problems


def _read_records(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def _to_bytes(header: list[str], records: list[list[str]], eol: str = "\n") -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator=eol)
    w.writerow(header)
    w.writerows(records)
    return buf.getvalue().encode("utf-8")


def _set_cell(records: list[list[str]], col: str, value: str) -> list[list[str]]:
    out = [r[:] for r in records]
    out[0][HEADER.index(col)] = value
    return out


def self_test(out: Path, requests: Path) -> int:
    """Each case: (name, broken file bytes, text the problem list must contain)."""
    import tempfile

    header, records = _read_records(out)
    base_problems = check(out, requests)
    if base_problems:
        print(f"FAIL: the base file {out} must pass before the self-test can run")
        for p in base_problems[:10]:
            print("  -", p)
        return 1

    first_cid = records[0][0]
    swapped = header[:]
    swapped[1], swapped[2] = swapped[2], swapped[1]
    extra_rec = records[0][:]
    extra_rec[0] = "case_does_not_exist"
    cases = [
        # row-level (the cases from the earlier manual check)
        ("missing record", _to_bytes(header, records[:-1]), "missing case_ids"),
        ("duplicate record", _to_bytes(header, records[:-1] + [records[0]]), "duplicate case_ids"),
        ("unexpected case_id", _to_bytes(header, records[:-1] + [extra_rec]), "unexpected case_ids"),
        ("short record", _to_bytes(header, [records[0][:-1]] + records[1:]), "fields, expected"),
        ("CRLF line endings", _to_bytes(header, records, eol="\r\n"), "CR characters"),
        # header
        ("misspelled header column", _to_bytes(["caseid"] + header[1:], records), "header mismatch"),
        ("header columns out of order", _to_bytes(swapped, records), "header mismatch"),
        ("missing header column", _to_bytes(header[:-1], records), "header mismatch"),
        ("no header row", _to_bytes(records[0], records[1:]), "header mismatch"),
        # unallocated amount
        ("whole amount written as 125.0",
         _to_bytes(header, _set_cell(records, "unallocated_budget_usd", "125.0")), "should be written 125"),
        ("amount not a number",
         _to_bytes(header, _set_cell(records, "unallocated_budget_usd", "n/a")), "is not a number"),
        # JSON cells
        ("invalid JSON", _to_bytes(header, _set_cell(records, "allocations_json", "[{bad")), "not valid JSON"),
        ("JSON object, not array", _to_bytes(header, _set_cell(records, "comparisons_json", '{"a":1}')),
         "not an array of objects"),
        ("array of non-objects", _to_bytes(header, _set_cell(records, "evidence_refs_json", "[1,2]")),
         "not an array of objects"),
        ("JSON null cell", _to_bytes(header, _set_cell(records, "decision_metrics_json", "null")),
         "not an array of objects"),
        ("non-compact JSON", _to_bytes(header, _set_cell(records, "creative_recommendations_json", "[ ]")),
         "not compact"),
        ("multi-line JSON", _to_bytes(header, _set_cell(records, "evidence_refs_json", "[\n]")), "not compact"),
        # encoding
        ("non-UTF-8 bytes", _to_bytes(header, records) + b"\xff\xfe", "not valid UTF-8"),
    ]

    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        for name, data, expect in cases:
            path = Path(tmp) / "broken.csv"
            path.write_bytes(data)
            problems = check(path, requests)
            hit = any(expect in p for p in problems)
            failures += not hit
            mark = "ok  " if hit else "MISS"
            shown = next((p for p in problems if expect in p), problems[0] if problems else "no problems reported")
            print(f"  {mark} {name:30} -> {shown[:90]}")
    print(f"(JSON cases edit the first record, {first_cid})")
    if failures:
        print(f"FAIL: {failures} of {len(cases)} broken files were not caught")
        return 1
    print(f"OK: all {len(cases)} broken files were caught")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "output.csv")
    ap.add_argument("--requests", type=Path, default=DEFAULT_DATASET / "marketing_requests.csv")
    ap.add_argument("--self-test", action="store_true", help="check that broken copies are caught")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test(args.out, args.requests)

    problems = check(args.out, args.requests)
    if problems:
        print(f"FAIL: {len(problems)} problems in {args.out}")
        for p in problems[:30]:
            print("  -", p)
        return 1
    print(f"OK: {args.out} matches {args.requests.name} (header, LF, UTF-8, case_id coverage, JSON cells)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
