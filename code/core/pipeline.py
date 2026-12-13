"""Runs the stages for one case, in a fixed order.

v1.0: evidence -> metrics -> allocation -> template composer -> validate.
v1.1: evidence -> Parser (model, checked in Python) -> metrics -> allocation
      -> template composer -> model Composer (text only, checked in Python)
      -> validate. With llm=None (--no-llm) both model stages are skipped and
      the output is exactly v1.0's.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.config import Config
from core.contracts import CaseResult, Request
from core.llm import LLMClient, UsageMeter
from core.trace import CaseTrace
from data.store import DataStore
from skills.compose_plan import skill as composer_model
from skills.compose_plan import template as composer
from skills.evidence import skill as evidence
from skills.metrics_allocation import skill as metrics_allocation
from skills.parse_request import skill as parser
from skills.validate import skill as validator


@dataclass(frozen=True)
class LLMContext:
    """What every model stage of a run shares: one client, one usage meter (with
    the run's max_run_usd cap) and the run configuration."""
    client: LLMClient
    meter: UsageMeter
    config: Config


def run_case(req: Request, store: DataStore, llm: LLMContext | None = None) -> tuple[CaseResult, CaseTrace]:
    trace = CaseTrace(req.case_id)
    pack = evidence.run(req, store, trace)
    intent = (parser.run(pack, trace, client=llm.client, meter=llm.meter, config=llm.config)
              if llm else None)
    metrics = metrics_allocation.compute_metrics(pack, trace, intent)
    alloc = metrics_allocation.allocate(pack, metrics, trace, intent)
    row = composer.compose(pack, metrics, alloc, trace)
    if llm:
        row = composer_model.run(pack, metrics, alloc, intent, row, trace,
                                 client=llm.client, meter=llm.meter, config=llm.config)
    validator.validate(row, pack, metrics, trace, intent)
    return row, trace
