"""OpenAI adapter for the model layer (Responses API, structured outputs).

The only module that imports openai. It turns one call into an LLMResult or
raises LLMOutputError, always with the usage, so call_stage can retry,
escalate and cost it. The API key comes from the environment
(OPENAI_API_KEY, loaded from .env by core.config.load_env) and is never logged.

No prompt_cache_options are set, so cache writes use the default 30m
retention and its cheaper write price.

input is passed through as given: a string, or a list of messages whose content
parts may include images ({"type": "input_image", "image_url": "data:..."}),
used only by the Creative Inspector.
"""
from __future__ import annotations

import os

import pydantic
from openai import OpenAI

from core.llm.base import LLMOutputError, LLMResult, Usage


def _usage(resp) -> Usage:
    u = getattr(resp, "usage", None)
    if u is None:
        return Usage()
    details = getattr(u, "input_tokens_details", None)
    cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
    w = getattr(details, "cache_write_tokens_details", None) if details else None
    return Usage(input_tokens=u.input_tokens or 0,
                 cached_tokens=cached,
                 output_tokens=u.output_tokens or 0,
                 write_30m_tokens=(getattr(w, "ttl_30m_tokens", 0) or 0) if w else 0,
                 write_12h_tokens=(getattr(w, "ttl_12h_tokens", 0) or 0) if w else 0)


def _refusal(resp) -> str | None:
    for item in resp.output or []:
        for part in getattr(item, "content", None) or []:
            if getattr(part, "type", None) == "refusal":
                return getattr(part, "refusal", "") or "refused"
    return None


class OpenAIClient:
    provider = "openai"

    def __init__(self, api_key: str | None = None, timeout: float = 120.0, max_retries: int = 3):
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set: add it to .env (see .env.example)")
        # The SDK itself retries connection errors, 429s and 5xx with backoff.
        self._client = OpenAI(api_key=key, timeout=timeout, max_retries=max_retries)

    def parse(self, *, model, instructions, input, schema, effort, max_output_tokens, cache_key) -> LLMResult:
        kwargs = dict(model=model, instructions=instructions, input=input, text_format=schema,
                      max_output_tokens=max_output_tokens, store=False)
        if effort:
            kwargs["reasoning"] = {"effort": effort}
        if cache_key:
            kwargs["prompt_cache_key"] = cache_key
        try:
            resp = self._client.responses.parse(**kwargs)
        except pydantic.ValidationError as exc:
            # The SDK raised while parsing, so the response (and its usage) is lost.
            # The tokens were still billed: this undercounts by one call's usage.
            raise LLMOutputError(f"schema mismatch: {exc.error_count()} errors") from exc

        usage = _usage(resp)
        if resp.status == "incomplete":
            reason = getattr(resp.incomplete_details, "reason", None) or "unknown"
            raise LLMOutputError(f"incomplete response ({reason})", usage)
        if (refusal := _refusal(resp)) is not None:
            raise LLMOutputError(f"refused: {refusal[:200]}", usage)
        if resp.output_parsed is None:
            raise LLMOutputError("no parsed output", usage)
        return LLMResult(parsed=resp.output_parsed, usage=usage, response_id=resp.id)
