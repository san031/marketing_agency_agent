"""Saved model answers, replayed for tests so a re-run costs $0.

Reads the files tests/test_intent.py writes (code/tests/.intent_cache, gitignored):
one file per answer, named <case_id>-<hash>.json, where the hash covers the
instructions, the answer schema, model + reasoning effort and the case input.
Any change to one of them is a miss, never a stale answer.

A miss raises LLMOutputError, so call_stage records it and falls back exactly
as it does for a failed call: no request is ever sent from here. With
record=<live client> (tests only, PAID), a miss is sent to that client and its
answer saved as <SchemaName>-<hash>.json. main.py never uses this; a scored run
always calls the model.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core.llm.base import LLMClient, LLMOutputError, LLMResult, Usage


def answer_hash(*, instructions: str, schema, model: str, effort: str, input: str) -> str:
    return hashlib.sha256("\x00".join([instructions, json.dumps(schema.model_json_schema(), sort_keys=True),
                                       f"{model}|effort={effort}", input]).encode("utf-8")).hexdigest()[:16]


class CachedAnswers:
    """An LLMClient that only replays saved answers (tokens and cost are 0)."""
    provider = "cache"

    def __init__(self, folder: Path, record: "LLMClient | None" = None):
        self.folder = folder
        self.record = record
        if record is not None:
            self.provider = record.provider

    def parse(self, *, model, instructions, input, schema, effort, max_output_tokens, cache_key):
        h = answer_hash(instructions=instructions, schema=schema, model=model, effort=effort, input=input)
        files = sorted(self.folder.glob(f"*-{h}.json"))
        if not files and self.record is not None:
            result = self.record.parse(model=model, instructions=instructions, input=input, schema=schema,
                                       effort=effort, max_output_tokens=max_output_tokens, cache_key=cache_key)
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.folder / f"{schema.__name__}-{h}.json", "w", encoding="utf-8", newline="\n") as f:
                json.dump({"model": model, "effort": effort, "raw": result.parsed.model_dump_json(),
                           "response_id": result.response_id}, f, ensure_ascii=False, indent=1)
            return result
        if not files:
            raise LLMOutputError(f"no saved answer for {model} effort={effort} ({h})")
        saved = json.loads(files[0].read_text(encoding="utf-8"))
        return LLMResult(parsed=schema.model_validate_json(saved["raw"]), usage=Usage(),
                         response_id=f"cache:{files[0].name}")
