"""Runs the stages for one case, in a fixed order.

v1.0: evidence -> metrics -> allocation -> template composer -> validate.
Later versions add model stages here; the stage functions stay the same.
"""
from __future__ import annotations

from core.contracts import CaseResult, Request
from core.trace import CaseTrace
from data.store import DataStore
from skills.compose_plan import template as composer
from skills.evidence import skill as evidence
from skills.metrics_allocation import skill as metrics_allocation
from skills.validate import skill as validator


def run_case(req: Request, store: DataStore) -> tuple[CaseResult, CaseTrace]:
    trace = CaseTrace(req.case_id)
    pack = evidence.run(req, store, trace)
    metrics = metrics_allocation.compute_metrics(pack, trace)
    alloc = metrics_allocation.allocate(pack, metrics, trace)
    row = composer.compose(pack, metrics, alloc, trace)
    validator.validate(row, pack, metrics, trace)
    return row, trace
