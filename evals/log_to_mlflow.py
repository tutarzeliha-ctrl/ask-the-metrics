"""Log eval result files to MLflow.

    python -m evals.log_to_mlflow                    # every file in evals/results/
    python -m evals.log_to_mlflow evals/results/2026-12-22_0018_openai_gpt-oss-20b.json

The eval runner does not depend on MLflow: it writes JSON, and this script reads it.
So a run can be logged later, and logging twice is safe: a file that already has a
run (tag results_file) is skipped.

The cost is recomputed from the tokens with today's evals/prices.yaml, so older runs
get the checked prices too. Runs from before token logging have no usage metrics.

Tracking is local: mlflow.db and mlruns/ in the repository root, not committed.
    mlflow ui --backend-store-uri sqlite:///mlflow.db
"""
import json
import sys
from pathlib import Path

from evals.cost import estimate_cost, load_prices

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "results"
TRACKING_URI = f"sqlite:///{(ROOT / 'mlflow.db').as_posix()}"
ARTIFACT_ROOT = (ROOT / "mlruns").as_uri()
EXPERIMENT = "ask-the-metrics-eval"


def run_record(data: dict, results_file: str, prices: dict) -> dict:
    """params, metrics and tags for one result file; no MLflow needed, so it is tested."""
    s = data["summary"]
    n = s["questions"]
    params = {k: s.get(k) for k in ("model", "date", "as_of", "questions",
                                    "context_sha256", "git_commit", "git_dirty")}
    params["eval_set"] = s.get("eval_set", "dev")   # runs before --set existed were dev
    metrics = {
        "selection_accuracy": s["selection_correct"] / n,
        "result_accuracy": s["result_correct"] / n,
        "selection_correct": s["selection_correct"],
        "invalid_outputs": s["invalid_outputs"],
        "json_retries": s.get("json_retries", 0),
    }
    for cat, score in s["by_category"].items():
        ok, total = (int(x) for x in score.split("/"))
        metrics[f"category_{cat}"] = ok / total
    usage = s.get("usage")
    if usage:
        for k in ("api_calls", "prompt_tokens", "completion_tokens",
                  "model_seconds_p50", "model_seconds_p95", "model_seconds_max"):
            if usage.get(k) is not None:
                metrics[k] = usage[k]
        cost = estimate_cost(usage["prompt_tokens"], usage["completion_tokens"],
                             s["model"], prices)
        if cost is not None:
            metrics["est_cost_usd"] = cost
    tags = {"results_file": results_file,
            "prices_checked_on": str(prices.get("checked_on")),
            "prices_verified": str(bool(prices.get("verified")))}
    run_name = f"{params['eval_set']}_{s['model'].split('/')[-1]}_{Path(results_file).stem[:15]}"
    return {"run_name": run_name, "params": params, "metrics": metrics, "tags": tags}


def main(paths: list[str]) -> int:
    import mlflow  # imported here: tests and the runner do not need MLflow

    files = [Path(p) for p in paths] or sorted(RESULTS.glob("*.json"))
    mlflow.set_tracking_uri(TRACKING_URI)
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(EXPERIMENT, artifact_location=ARTIFACT_ROOT)
    mlflow.set_experiment(EXPERIMENT)
    prices = load_prices()
    logged = skipped = 0
    for f in files:
        name = f.name
        if not mlflow.search_runs(filter_string=f"tags.results_file = '{name}'").empty:
            skipped += 1
            continue
        rec = run_record(json.loads(f.read_text(encoding="utf-8")), name, prices)
        with mlflow.start_run(run_name=rec["run_name"]):
            mlflow.log_params(rec["params"])
            mlflow.log_metrics(rec["metrics"])
            mlflow.set_tags(rec["tags"])
            mlflow.log_artifact(str(f))
        logged += 1
        print(f"logged  {name}")
    print(f"{logged} logged, {skipped} already in MLflow")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
