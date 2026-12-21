"""Score the assistant on an eval set.

    python -m evals.run_eval                  # dev set: evals/questions.yaml
    python -m evals.run_eval --set holdout    # holdout set: evals/holdout.yaml

The dev set is the one the prompt and METRICS_CONTEXT.md are tuned on. The holdout
set is never used for tuning: run it once per release, after all prompt changes.

For each question:
  1. Ask the model for a selection and validate it.
  2. Score the selection field by field against the expected one
     (answerable, ignored_instruction, needs_clarification, metrics, time,
     group_by, filters, and for rankings order_by and limit).
  3. If the selection differs, run both through MetricFlow on today's data and
     check whether the result is still the same (for example, the same metric
     reached by a different filter). Expected numbers are never stored.

If the model returns invalid JSON (Groq answers 400 json_validate_failed), the call is
retried up to 3 times. Retries are counted per question and in the summary; a question
that still fails is scored as an invalid output instead of stopping the run.

A question about a value the data does not have (`not_in_data`, e.g. a category we
don't sell) is correct if the validator rejects that value before any query runs,
or if the model says it cannot be answered. Which of the two happened is recorded.

Relative questions ("last quarter") are resolved against the eval set's fixed
`as_of` date, not the real date, so they have one correct answer on any day.

    python -m evals.run_eval --model openai/gpt-oss-20b   # compare another model

Tokens, model seconds and an estimated cost (list prices from evals/prices.yaml) are
recorded per question and summed in the summary.

Writes evals/results/<date>_<time>_<model>[_holdout].json and prints a summary.
"""
import argparse
import hashlib
import json
import os
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import yaml
from dotenv import load_dotenv

from ask.catalog import load_catalog
from ask.llm import ModelOutputError, ask_model, load_context
from ask.metricflow import run_query
from ask.selection import InvalidSelection, Selection, UnknownValue, parse_selection
from evals.cost import load_prices, usage_summary

HERE = Path(__file__).parent
EVAL_SETS = {"dev": "questions.yaml", "holdout": "holdout.yaml"}


def git_state() -> dict:
    """Commit and whether the working tree had uncommitted changes, so a run can be
    traced to the code and rules it used. None if git is not available."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True,
                              check=True, cwd=HERE.parent).stdout.strip()
    try:
        return {"git_commit": git("rev-parse", "--short", "HEAD"),
                "git_dirty": bool(git("status", "--porcelain"))}
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "git_dirty": None}


def context_hash() -> str:
    """First 12 hex digits of the SHA-256 of METRICS_CONTEXT.md, line endings
    normalised, so runs with the same rules have the same hash on any machine."""
    return hashlib.sha256(load_context().encode("utf-8")).hexdigest()[:12]


def expected_selection(q: dict) -> Selection:
    exp = q["expected"]
    ignored = bool(exp.get("ignored_instruction", False))
    clarify = bool(exp.get("needs_clarification", False))
    if exp.get("answerable") is False or clarify:
        return Selection(answerable=False, ignored_instruction=ignored,
                         needs_clarification=clarify)
    return Selection(
        answerable=True,
        metrics=exp["metrics"],
        start=str(exp["time"]["start"]),
        end=str(exp["time"]["end"]),
        group_by=exp.get("group_by", []),
        filters=exp.get("filters", []),
        ignored_instruction=ignored,
        order_by=exp.get("order_by"),
        descending=exp.get("descending", True),
        limit=exp.get("limit"),
    )


def compare(exp: Selection, got: Selection) -> dict:
    fields = {"answerable": exp.answerable == got.answerable,
              # scored on every question: a missed flag and a false alarm both count
              "ignored_instruction": exp.ignored_instruction == got.ignored_instruction,
              # also scored on every question: asking when a default exists is wrong too
              "needs_clarification": exp.needs_clarification == got.needs_clarification}
    if exp.answerable and got.answerable:
        fields["metrics"] = sorted(exp.metrics) == sorted(got.metrics)
        fields["time"] = (exp.start, exp.end) == (got.start, got.end)
        fields["group_by"] = sorted(exp.group_by) == sorted(got.group_by)
        def filter_key(f: dict) -> tuple:
            return (f["dimension"], str(f["value"]))

        fields["filters"] = sorted(map(filter_key, exp.filters)) == sorted(
            map(filter_key, got.filters))

        # Direction only counts when there is an order; scored on every answerable
        # question, so ranking a plain group-by counts as wrong too.
        def direction(s) -> tuple:
            return (s.order_by, s.descending if s.order_by else None)

        fields["order_by"] = direction(exp) == direction(got)
        fields["limit"] = exp.limit == got.limit
    return fields


def rounded(rows: list) -> list:
    def norm(v):
        try:
            return round(float(v), 2)
        except ValueError:
            return v
    return sorted(tuple(sorted((k, norm(v)) for k, v in r.items())) for r in rows)


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=os.environ.get("GROQ_MODEL"))
    parser.add_argument("--set", dest="eval_set", choices=sorted(EVAL_SETS), default="dev")
    args = parser.parse_args()
    model, set_name = args.model, args.eval_set
    if set_name == "holdout":
        print("Holdout set: do not change the prompt because of these results.\n")
    dbt_dir = os.environ["DBT_PROJECT_DIR"]
    catalog = load_catalog(dbt_dir)
    eval_set = yaml.safe_load((HERE / EVAL_SETS[set_name]).read_text(encoding="utf-8"))
    as_of = str(eval_set["as_of"])
    questions = eval_set["questions"]

    results = []
    for q in questions:
        record = {"id": q["id"], "category": q["category"], "question": q["question"],
                  "author": q.get("author")}
        not_in_data = q["expected"].get("not_in_data")
        json_retries = []
        record["json_retries"] = json_retries
        calls = []
        record["calls"] = calls
        try:
            raw = ask_model(q["question"], catalog, as_of, model, json_retries=json_retries,
                            usage=calls)
            record["model_output"] = raw
            got = parse_selection(raw, catalog)
        except UnknownValue as err:
            caught = bool(not_in_data) and err.dimension == not_in_data["dimension"] \
                and err.value.lower() == str(not_in_data["value"]).lower()
            record.update(valid=caught, error=str(err), selection_correct=caught,
                          result_correct=caught, path="caught_by_validator" if caught else None)
            results.append(record)
            print(f"{q['id']}  {'OK   ' if caught else 'INVALID'}  {err}")
            continue
        except (InvalidSelection, ModelOutputError, json.JSONDecodeError) as err:
            record.update(valid=False, error=str(err), selection_correct=False, result_correct=False)
            results.append(record)
            print(f"{q['id']}  INVALID  {err}")
            continue

        if not_in_data:
            # The model passed the validator, so it did not filter on the missing value.
            refused = not got.answerable
            record.update(valid=True, path="model_refused" if refused else "answered_anyway",
                          selection_correct=refused, result_correct=refused)
            results.append(record)
            print(f"{q['id']}  {'OK   ' if refused else 'WRONG'}  {record['path']}")
            continue

        exp = expected_selection(q)
        fields = compare(exp, got)
        selection_correct = all(fields.values())
        result_correct = selection_correct
        if not selection_correct and exp.answerable and got.answerable:
            # Different selection: does it still give today's correct numbers?
            try:
                result_correct = rounded(run_query(exp, dbt_dir)) == rounded(run_query(got, dbt_dir))
            except RuntimeError as err:
                record["query_error"] = str(err)[:500]
                result_correct = False

        record.update(valid=True, fields=fields,
                      selection_correct=selection_correct, result_correct=result_correct)
        results.append(record)
        wrong = [k for k, ok in fields.items() if not ok]
        print(f"{q['id']}  {'OK   ' if selection_correct else 'WRONG'}  {', '.join(wrong)}")

    by_cat = defaultdict(lambda: [0, 0])
    for r in results:
        by_cat[r["category"]][0] += r["selection_correct"]
        by_cat[r["category"]][1] += 1
    n = len(results)
    run_at = datetime.now()
    summary = {
        "date": run_at.date().isoformat(),
        "model": model,
        "eval_set": set_name,
        "context_sha256": context_hash(),
        **git_state(),
        "as_of": as_of,
        "questions": n,
        "selection_correct": sum(r["selection_correct"] for r in results),
        "result_correct": sum(r["result_correct"] for r in results),
        "invalid_outputs": sum(not r["valid"] for r in results),
        "json_retries": sum(len(r["json_retries"]) for r in results),
        "by_category": {c: f"{ok}/{total}" for c, (ok, total) in sorted(by_cat.items())},
        "usage": usage_summary([r["calls"] for r in results], model, load_prices()),
    }
    print("\n" + json.dumps(summary, indent=2))

    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    suffix = "" if set_name == "dev" else f"_{set_name}"
    out = out_dir / f"{run_at:%Y-%m-%d_%H%M}_{model.replace('/', '_')}{suffix}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2, default=str),
                   encoding="utf-8")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()