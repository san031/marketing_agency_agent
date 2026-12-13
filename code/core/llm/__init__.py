"""Model layer. Skills call models only through call_stage().

base.py is provider-neutral (usage meter, cost cap, retry/escalate/fallback).
openai_client.py is the only module that imports openai; it is imported
lazily by make_client() so --no-llm runs and tests work without it.
"""
from core.llm.base import (BudgetExceeded, LLMClient, LLMOutputError, LLMResult, Usage, UsageMeter,
                           call_stage)

__all__ = ["BudgetExceeded", "LLMClient", "LLMOutputError", "LLMResult", "Usage", "UsageMeter",
           "call_stage", "make_client"]


def make_client(provider: str = "openai") -> LLMClient:
    if provider == "openai":
        from core.llm.openai_client import OpenAIClient
        return OpenAIClient()
    raise ValueError(f"unknown provider {provider!r}")
