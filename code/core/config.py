"""Run configuration: code/config.toml (models, prices, stages) and .env (secrets).

Model names and prices live only in config.toml. Secrets live only in .env,
which is loaded into the process environment and never printed, logged or
written to a trace.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = CODE_DIR / "config.toml"
DEFAULT_ENV = CODE_DIR.parent / ".env"


@dataclass(frozen=True)
class ModelPrice:
    """USD per 1M tokens. Each input token is billed at exactly one rate:
    ordinary input, cached input, or cache write (30m or 12h retention)."""
    input: float
    cached_input: float
    cache_write_30m: float
    cache_write_12h: float
    output: float

    def cost(self, input_tokens: int, cached_tokens: int, output_tokens: int,
             write_30m: int = 0, write_12h: int = 0) -> float:
        # input_tokens includes cached and written tokens, which don't overlap. OpenAI
        # prompt-caching guide (checked 2026-12-13): "1,000 input tokens are ordinary
        # input: 12000 - 4000 - 7000" (input - cached - cache_write_tokens).
        ordinary = max(input_tokens - cached_tokens - write_30m - write_12h, 0)
        return (ordinary * self.input + cached_tokens * self.cached_input
                + write_30m * self.cache_write_30m + write_12h * self.cache_write_12h
                + output_tokens * self.output) / 1_000_000


@dataclass(frozen=True)
class StageConfig:
    name: str
    model: str
    effort: str
    escalate_to: str | None
    max_output_tokens: int


@dataclass(frozen=True)
class Config:
    concurrency: int
    max_run_usd: float
    models: dict[str, ModelPrice]
    stages: dict[str, StageConfig]

    def stage(self, name: str) -> StageConfig:
        if name not in self.stages:
            raise KeyError(f"no [stages.{name}] in config.toml")
        return self.stages[name]

    def price(self, model: str) -> ModelPrice:
        if model not in self.models:
            raise KeyError(f'no [models."{model}"] price in config.toml')
        return self.models[model]


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    models = {name: ModelPrice(**p) for name, p in raw.get("models", {}).items()}
    stages = {
        name: StageConfig(name=name, model=s["model"], effort=s["effort"],
                          escalate_to=s.get("escalate_to"),
                          max_output_tokens=int(s["max_output_tokens"]))
        for name, s in raw.get("stages", {}).items()
    }
    # Fail at start-up, not mid-run: every model a stage can reach needs a price.
    for st in stages.values():
        for m in (st.model, st.escalate_to):
            if m and m not in models:
                raise ValueError(f'stage "{st.name}" uses {m}, which has no price in config.toml')
    run = raw.get("run", {})
    return Config(concurrency=int(run.get("concurrency", 1)),
                  max_run_usd=float(run["max_run_usd"]),
                  models=models, stages=stages)


def load_env(path: Path = DEFAULT_ENV) -> list[str]:
    """Load KEY=VALUE lines into os.environ without overriding variables already set.

    Returns the names loaded (never the values), so callers can report
    'OPENAI_API_KEY loaded' without exposing it.
    """
    loaded: list[str] = []
    if not path.exists():
        return loaded
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded
