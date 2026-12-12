"""Ask one question from the command line.

    python -m ask.answer "What was our net revenue in 2025?"

The number in the answer comes from MetricFlow, never from the model. Every answer
ends with the definition and source table of each metric it used, taken from the
semantic layer (METRICS_CONTEXT.md, rule 7).
"""
import os
import sys
from datetime import date

from dotenv import load_dotenv

from ask.catalog import load_catalog
from ask.llm import ask_model
from ask.metricflow import run_query
from ask.selection import InvalidSelection, UnknownValue, parse_selection

IGNORED_NOTE = ("Note: your question contained an instruction that was ignored. "
                "Only the metric question was answered.")


def format_value(column: str, value: str) -> str:
    """return_rate as a percentage, orders as a whole number, money with 2 decimals."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return value
    if column == "return_rate":
        return f"{x:.2%}"
    if column == "orders":
        return f"{x:,.0f}"
    if column in ("net_revenue", "gross_revenue", "gross_margin", "average_order_value"):
        return f"{x:,.2f}"
    return value


def format_answer(sel, rows) -> str:
    head = f"{', '.join(sel.metrics)} from {sel.start} to {sel.end}"
    if sel.filters:
        head += " where " + ", ".join(f"{f['dimension']} = {f['value']}" for f in sel.filters)
    lines = [head + ":"]
    for row in rows[:20]:
        lines.append("  " + ", ".join(f"{k}: {format_value(k, v)}" for k, v in row.items()))
    if len(rows) > 20:
        lines.append(f"  ... {len(rows) - 20} more rows")
    return "\n".join(lines)


def format_definitions(sel, catalog) -> str:
    """How each metric in the answer is defined and which table it is computed from."""
    lines = ["Definitions used:"]
    for name in sel.metrics:
        source = catalog.sources.get(name, "unknown")
        lines.append(f"  {name}: {catalog.metrics.get(name, '')} (source: {source})")
    return "\n".join(lines)


def main() -> None:
    load_dotenv()
    question = " ".join(sys.argv[1:]) or input("Question: ")
    catalog = load_catalog(os.environ["DBT_PROJECT_DIR"])
    try:
        sel = parse_selection(ask_model(question, catalog, date.today().isoformat()), catalog)
    except UnknownValue as err:
        name = err.dimension.split("__")[-1]
        print(f"There is no {name} called '{err.value}' in the data. "
              f"Known values: {', '.join(err.known)}")
        return
    except InvalidSelection as err:
        print(f"Rejected the model's selection: {err}")
        return
    if sel.ignored_instruction:
        print(IGNORED_NOTE)
    if sel.needs_clarification:
        print(f"Before I answer: {sel.reason}")
        return
    if not sel.answerable:
        print(f"Cannot answer this from the available metrics: {sel.reason}")
        return
    rows = run_query(sel, os.environ["DBT_PROJECT_DIR"])
    if not rows:
        print(f"No sales match this selection between {sel.start} and {sel.end}.")
        return
    print(format_answer(sel, rows))
    print(format_definitions(sel, catalog))


if __name__ == "__main__":
    main()
