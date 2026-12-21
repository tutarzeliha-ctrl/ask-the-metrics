"""Offline: what goes to MLflow for one result file (MLflow itself is not needed)."""
from evals.log_to_mlflow import run_record

PRICES = {"checked_on": "2026-12-22", "verified": True,
          "models": {"m/x": {"input_per_million": 1.0, "output_per_million": 2.0}}}


def summary(**extra):
    s = {"model": "m/x", "date": "2026-12-22", "as_of": "2026-12-09", "questions": 4,
         "selection_correct": 3, "result_correct": 4, "invalid_outputs": 0,
         "json_retries": 1, "by_category": {"simple": "2/2", "ranking": "1/2"}}
    s.update(extra)
    return {"summary": s, "results": []}


def test_accuracy_and_categories():
    rec = run_record(summary(), "f.json", PRICES)
    m = rec["metrics"]
    assert m["selection_accuracy"] == 0.75 and m["result_accuracy"] == 1.0
    assert m["category_simple"] == 1.0 and m["category_ranking"] == 0.5


def test_cost_is_recomputed_with_todays_prices():
    usage = {"api_calls": 4, "prompt_tokens": 1_000_000, "completion_tokens": 500_000,
             "model_seconds_p50": 0.4, "model_seconds_p95": 0.9, "model_seconds_max": 1.0,
             "est_cost_usd": 999}
    m = run_record(summary(usage=usage), "f.json", PRICES)["metrics"]
    assert m["est_cost_usd"] == 2.0          # 1M x $1 + 0.5M x $2, not the stored 999
    assert m["model_seconds_p95"] == 0.9


def test_old_runs_without_usage_or_eval_set():
    rec = run_record(summary(), "old.json", PRICES)
    assert rec["params"]["eval_set"] == "dev"
    assert "est_cost_usd" not in rec["metrics"]
    assert rec["tags"]["results_file"] == "old.json"
