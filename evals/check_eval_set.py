"""Check that every expected selection in evals/questions.yaml is itself valid.

    python -m evals.check_eval_set

An expectation that names a metric, dimension or filter value the validator would
reject can never be matched, so the question would fail for every model. This runs
offline: the catalog comes from the committed value list and the metric names the
assistant answers with; no Groq or BigQuery call is made.
"""
import json
import sys
from pathlib import Path

import yaml

from ask.catalog import PUBLIC_METRICS, TIME_GRAINS, VALUES_FILE, Catalog
from ask.selection import InvalidSelection, UnknownValue, parse_selection

HERE = Path(__file__).parent


def offline_catalog() -> Catalog:
    values = json.loads(VALUES_FILE.read_text(encoding="utf-8"))["values"]
    return Catalog(
        metrics={m: "" for m in PUBLIC_METRICS},
        dimensions={d: "" for d in values},
        time_dimensions=[f"metric_time__{g}" for g in TIME_GRAINS],
        dimension_values=values,
    )


def main() -> int:
    catalog = offline_catalog()
    eval_set = yaml.safe_load((HERE / "questions.yaml").read_text(encoding="utf-8"))
    problems = []
    for q in eval_set["questions"]:
        exp = q["expected"]
        if "not_in_data" in exp:
            nid = exp["not_in_data"]
            known = catalog.dimension_values.get(nid["dimension"])
            if known is None:
                problems.append(f"{q['id']}: unknown dimension {nid['dimension']}")
            elif str(nid["value"]).lower() in (k.lower() for k in known):
                problems.append(f"{q['id']}: {nid['value']!r} does exist in the data")
            continue
        clarify = exp.get("needs_clarification", False)
        data = {"answerable": False if clarify else exp.get("answerable", True),
                "ignored_instruction": exp.get("ignored_instruction", False),
                "needs_clarification": clarify,
                "reason": "expected clarification" if clarify else ""}
        if data["answerable"]:
            data.update(metrics=exp["metrics"],
                        time={"start": str(exp["time"]["start"]), "end": str(exp["time"]["end"])},
                        group_by=exp.get("group_by", []), filters=exp.get("filters", []),
                        order_by=exp.get("order_by"), descending=exp.get("descending", True),
                        limit=exp.get("limit"))
        try:
            parse_selection(data, catalog)
        except (InvalidSelection, UnknownValue) as err:
            problems.append(f"{q['id']}: {err}")

    for p in problems:
        print(p)
    print(f"{len(eval_set['questions'])} questions checked, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
