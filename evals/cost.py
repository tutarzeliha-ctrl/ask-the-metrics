"""Token, latency and cost figures for an eval run.

Prices live in evals/prices.yaml with the date they were checked, never in code: they
change (Groq raised the gpt-oss prices in December 2026). The cost is an estimate at
list price; on Groq's free tier nothing is billed.
"""
import math
from pathlib import Path

import yaml

PRICES_FILE = Path(__file__).parent / "prices.yaml"


def load_prices(path: Path = PRICES_FILE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least pct% of values at or
    below it. With 16 to 35 questions, p95 is close to the slowest call; read it so."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def estimate_cost(prompt_tokens: int, completion_tokens: int, model: str,
                  prices: dict) -> float | None:
    """US dollars at list price, or None if the model has no price in prices.yaml."""
    p = prices.get("models", {}).get(model)
    if p is None:
        return None
    return (prompt_tokens * p["input_per_million"]
            + completion_tokens * p["output_per_million"]) / 1_000_000


def usage_summary(calls_per_question: list[list[dict]], model: str, prices: dict) -> dict:
    """calls_per_question: for each question, the usage entries of its API calls."""
    prompt = sum(c["prompt_tokens"] or 0 for calls in calls_per_question for c in calls)
    completion = sum(c["completion_tokens"] or 0 for calls in calls_per_question for c in calls)
    missing = sum(c["prompt_tokens"] is None for calls in calls_per_question for c in calls)
    seconds = [sum(c["seconds"] for c in calls) for calls in calls_per_question if calls]
    cost = estimate_cost(prompt, completion, model, prices)
    return {
        "api_calls": sum(len(calls) for calls in calls_per_question),
        "calls_without_usage": missing,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "model_seconds_p50": percentile(seconds, 50),
        "model_seconds_p95": percentile(seconds, 95),
        "model_seconds_max": max(seconds) if seconds else None,
        "est_cost_usd": round(cost, 6) if cost is not None else None,
        "prices_checked_on": str(prices.get("checked_on")),
        "prices_verified": bool(prices.get("verified", False)),
    }
