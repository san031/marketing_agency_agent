"""The only writer of output.csv (UTF-8, LF, compact single-line JSON)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from core.contracts import CaseResult

HEADER = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _amount(value) -> str:
    """Whole amounts as 15, not 15.0, matching sample_output.csv; others as 12.5."""
    x = float(value)
    return _j(int(x) if x.is_integer() else x)


def write_csv(rows: list[CaseResult], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(HEADER)
        for r in rows:
            w.writerow([
                r.case_id,
                _j(r.allocations),
                _amount(r.unallocated_budget_usd),
                _j(r.decision_metrics),
                _j(r.creative_recommendations),
                _j(r.comparisons),
                _j(r.evidence_refs),
                r.rationale,
            ])
