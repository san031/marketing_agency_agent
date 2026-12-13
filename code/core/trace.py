"""Per-case trace: what each stage did, what it decided and why.

A trace is the scored agent trace for the submission, the evaluator's input
and the main debugging tool. Each decision carries a reason code so a reader
(or the evaluator) can check it without re-running the pipeline.
"""
from __future__ import annotations

import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class CaseTrace:
    def __init__(self, case_id: str):
        self.case_id = case_id
        self.stages: list[dict[str, Any]] = []
        self.decisions: list[dict[str, Any]] = []
        self.llm_calls: list[dict[str, Any]] = []  # filled from v1.1 on
        self.issues: list[dict[str, Any]] = []

    @contextmanager
    def stage(self, name: str):
        entry: dict[str, Any] = {"stage": name, "status": "ok"}
        start = time.perf_counter()
        try:
            yield entry
        except Exception as exc:  # recorded, then re-raised
            entry["status"] = "error"
            entry["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            entry["ms"] = round((time.perf_counter() - start) * 1000, 1)
            self.stages.append(entry)

    def decide(self, code: str, detail: str, **refs: Any) -> None:
        self.decisions.append({"code": code, "detail": detail, **refs})

    def issue(self, code: str, detail: str) -> None:
        self.issues.append({"code": code, "detail": detail})

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "stages": self.stages,
            "decisions": self.decisions,
            "llm_calls": self.llm_calls,
            "issues": self.issues,
        }

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{self.case_id}.json").write_text(
            json.dumps(self.to_dict(), indent=2, default=str), encoding="utf-8"
        )


def write_manifest(folder: Path, **info: Any) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    info.setdefault("written_at", datetime.now(timezone.utc).isoformat())
    (folder / "run_manifest.json").write_text(json.dumps(info, indent=2, default=str), encoding="utf-8")
