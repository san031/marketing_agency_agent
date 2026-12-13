"""Provider-neutral model layer: errors, results, usage meter, and call_stage().

call_stage() is the only way a skill calls a model. Per stage it tries the
stage model, retries once on it, escalates once to `escalate_to`, then
returns None so the skill falls back to its template text. Every attempt,
including failed ones, is recorded in trace.llm_calls with its tokens and cost.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from core.config import Config
from core.trace import CaseTrace

T = TypeVar("T", bound=BaseModel)


class BudgetExceeded(Exception):
    """No new call is allowed: the run's max_run_usd would be passed."""


class LLMOutputError(Exception):
    """The call returned but its output can't be used (refusal, truncated, schema mismatch).

    Carries the usage so failed attempts are still counted and costed.
    """
    def __init__(self, message: str, usage: "Usage | None" = None):
        super().__init__(message)
        self.usage = usage


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0       # all input, including cached and written tokens
    cached_tokens: int = 0
    output_tokens: int = 0
    write_30m_tokens: int = 0   # cache writes, default retention
    write_12h_tokens: int = 0   # cache writes, 12h retention (not used by this project)

    @property
    def ordinary_input(self) -> int:
        """Input billed at the plain input price. Negative means the provider's
        token breakdown doesn't add up the way core.config.ModelPrice assumes."""
        return self.input_tokens - self.cached_tokens - self.write_30m_tokens - self.write_12h_tokens


@dataclass(frozen=True)
class LLMResult:
    parsed: BaseModel
    usage: Usage
    response_id: str | None = None


class LLMClient(Protocol):
    """What a provider adapter must offer. Raises LLMOutputError for unusable output."""
    provider: str

    def parse(self, *, model: str, instructions: str, input: str | list, schema: type[T],
              effort: str, max_output_tokens: int, cache_key: str | None) -> LLMResult: ...


@dataclass
class _ModelTotals:
    calls: int = 0
    failed_calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    write_30m_tokens: int = 0
    write_12h_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class UsageMeter:
    """Thread-safe run totals with a hard USD cap.

    Before a call, it reserves that call's worst case (estimated input, all
    billed at the 12h cache-write price, the dearest input rate, plus the full
    max_output_tokens). The call goes ahead only if
    spent + reserved stays under max_run_usd. That way 8 parallel calls
    can't overshoot the cap together. After the call, the reservation is
    swapped for the real cost.
    """
    config: Config
    spent_usd: float = 0.0
    reserved_usd: float = 0.0
    by_model: dict[str, _ModelTotals] = field(default_factory=lambda: defaultdict(_ModelTotals))
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def reserve(self, model: str, input_chars: int, max_output_tokens: int) -> float:
        price = self.config.price(model)
        est_input = input_chars // 3 + 1  # ~3 chars/token, generous
        worst = price.cost(est_input, 0, max_output_tokens, write_12h=est_input)
        with self._lock:
            if self.spent_usd + self.reserved_usd + worst > self.config.max_run_usd:
                raise BudgetExceeded(
                    f"spent ${self.spent_usd:.4f} + reserved ${self.reserved_usd:.4f} + "
                    f"${worst:.4f} for this call > max_run_usd ${self.config.max_run_usd}")
            self.reserved_usd += worst
        return worst

    def settle(self, model: str, reserved: float, usage: Usage, ok: bool) -> float:
        cost = self.config.price(model).cost(usage.input_tokens, usage.cached_tokens, usage.output_tokens,
                                             usage.write_30m_tokens, usage.write_12h_tokens)
        with self._lock:
            self.reserved_usd -= reserved
            self.spent_usd += cost
            t = self.by_model[model]
            t.calls += 1
            t.failed_calls += 0 if ok else 1
            t.input_tokens += usage.input_tokens
            t.cached_tokens += usage.cached_tokens
            t.write_30m_tokens += usage.write_30m_tokens
            t.write_12h_tokens += usage.write_12h_tokens
            t.output_tokens += usage.output_tokens
            t.cost_usd += cost
        return cost

    def summary(self) -> dict[str, Any]:
        """For the run manifest and usage_report.md."""
        with self._lock:
            models = {m: vars(t).copy() for m, t in self.by_model.items()}
            total = {k: sum(t[k] for t in models.values())
                     for k in ("calls", "failed_calls", "input_tokens", "cached_tokens", "write_30m_tokens",
                               "write_12h_tokens", "output_tokens", "cost_usd")}
            return {"max_run_usd": self.config.max_run_usd, "by_model": models, "total": total}


IMAGE_CHARS = 6000   # reserve ~2,000 tokens per image (3 chars/token), above a high-detail image's cost


def input_chars(input: str | list) -> int:
    """Size of a call's input for the meter's worst-case reservation. A list input is
    Responses API messages: text parts count by length, each image as IMAGE_CHARS."""
    if isinstance(input, str):
        return len(input)
    n = 0
    for msg in input:
        for part in msg.get("content", []) if isinstance(msg.get("content"), list) else [msg]:
            n += IMAGE_CHARS if part.get("type") == "input_image" else len(str(part.get("text", part.get("content", ""))))
    return n


def call_stage(*, client: LLMClient, meter: UsageMeter, config: Config, stage: str,
               instructions: str, input: str | list, schema: type[T], trace: CaseTrace,
               cache_key: str | None = None) -> T | None:
    """Run one model stage. Returns the parsed object, or None meaning 'use the template'.

    input is text, or a list of Responses API messages when the stage sends images."""
    st = config.stage(stage)
    attempts = [(st.model, 1), (st.model, 2)] + ([(st.escalate_to, 3)] if st.escalate_to else [])
    for model, n in attempts:
        rec: dict[str, Any] = {"stage": stage, "provider": client.provider, "model": model,
                               "attempt": n, "effort": st.effort}
        try:
            reserved = meter.reserve(model, len(instructions) + input_chars(input), st.max_output_tokens)
        except BudgetExceeded as exc:
            rec.update(status="budget_exceeded", error=str(exc))
            trace.llm_calls.append(rec)
            trace.issue("llm_budget_exceeded", f"{stage}: fell back to template")
            return None
        start = time.perf_counter()
        usage, ok, parsed, err = Usage(), False, None, None
        try:
            result = client.parse(model=model, instructions=instructions, input=input, schema=schema,
                                  effort=st.effort, max_output_tokens=st.max_output_tokens,
                                  cache_key=cache_key)
            usage, parsed, ok = result.usage, result.parsed, True
            rec["response_id"] = result.response_id
        except LLMOutputError as exc:
            usage, err = exc.usage or Usage(), f"LLMOutputError: {exc}"
        except Exception as exc:  # network or API error after the SDK's own retries
            err = f"{type(exc).__name__}: {exc}"
        finally:
            cost = meter.settle(model, reserved, usage, ok)
        rec.update(status="ok" if ok else "error", ms=round((time.perf_counter() - start) * 1000, 1),
                   input_tokens=usage.input_tokens, cached_tokens=usage.cached_tokens,
                   write_30m_tokens=usage.write_30m_tokens, write_12h_tokens=usage.write_12h_tokens,
                   output_tokens=usage.output_tokens, cost_usd=round(cost, 6))
        if err:
            rec["error"] = err[:500]
        if usage.ordinary_input < 0:
            trace.issue("usage_mismatch", f"{stage}/{model}: cached + written > input_tokens "
                                          f"({usage}); cost may be understated")
        trace.llm_calls.append(rec)
        if ok:
            return parsed  # type: ignore[return-value]
    trace.issue("llm_fallback", f"{stage}: all {len(attempts)} attempts failed; used template")
    return None
