"""Ask one question from the command line.

    python -m ask.answer "What was our net revenue in 2025?"

The number in the answer comes from MetricFlow, never from the model.
"""
import os
import sys
from datetime import date

from dotenv import load_dotenv

from ask.catalog import load_catalog
from ask.llm import ask_model
from ask.metricflow import run_query
from ask.selection import InvalidSelection, parse_selection


def format_answer(sel, rows) -> str:
    head = f"{', '.join(sel.metrics)} from {sel.start} to {sel.end}"
    if sel.filters:
        head += " where " + ", ".join(f"{f['dimension']} = {f['value']}" for f in sel.filters)
    lines = [head + ":"]
    for row in rows[:20]:
        lines.append("  " + ", ".join(f"{k}: {v}" for k, v in row.items()))
    if len(rows) > 20:
        lines.append(f"  ... {len(rows) - 20} more rows")
    return "\n".join(lines)


def main() -> None:
    load_dotenv()
    question = " ".join(sys.argv[1:]) or input("Question: ")
    catalog = load_catalog(os.environ["DBT_PROJECT_DIR"])
    try:
        sel = parse_selection(ask_model(question, catalog, date.today().isoformat()), catalog)
    except InvalidSelection as err:
        print(f"Rejected the model's selection: {err}")
        return
    if not sel.answerable:
        print(f"Cannot answer this from the available metrics: {sel.reason}")
        return
    print(format_answer(sel, run_query(sel, os.environ["DBT_PROJECT_DIR"])))


if __name__ == "__main__":
    main()