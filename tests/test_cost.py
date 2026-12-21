"""Offline: cost and latency figures of an eval run."""
from evals.cost import estimate_cost, load_prices, percentile, usage_summary

PRICES = {"checked_on": "2026-12-21", "verified": True,
          "models": {"m": {"input_per_million": 0.50, "output_per_million": 2.00}}}


def test_cost_at_list_price():
    # 2,000,000 input tokens at $0.50 + 100,000 output tokens at $2.00 = $1.20
    assert estimate_cost(2_000_000, 100_000, "m", PRICES) == 1.2


def test_unknown_model_has_no_cost():
    assert estimate_cost(1000, 10, "other", PRICES) is None


def test_percentile_nearest_rank():
    values = list(range(1, 21))          # 1..20
    assert percentile(values, 50) == 10
    assert percentile(values, 95) == 19
    assert percentile([], 95) is None


def test_summary_sums_retries_and_skips_questions_without_calls():
    calls = [[{"prompt_tokens": 100, "completion_tokens": 10, "seconds": 0.5},
              {"prompt_tokens": 100, "completion_tokens": 20, "seconds": 0.7}],
             [],
             [{"prompt_tokens": None, "completion_tokens": None, "seconds": 0.2}]]
    s = usage_summary(calls, "m", PRICES)
    assert (s["api_calls"], s["calls_without_usage"]) == (3, 1)
    assert (s["prompt_tokens"], s["completion_tokens"]) == (200, 30)
    assert s["model_seconds_max"] == 1.2


def test_prices_file_names_both_models():
    prices = load_prices()
    assert {"openai/gpt-oss-120b", "openai/gpt-oss-20b"} <= set(prices["models"])
    assert "checked_on" in prices and "verified" in prices
