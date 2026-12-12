"""Offline: METRICS_CONTEXT.md stays in step with the catalog and reaches the model."""
import re

import pytest

from ask.answer import format_definitions
from ask.catalog import PUBLIC_METRICS, Catalog
from ask.llm import CONTEXT_FILE, build_prompt, load_context
from ask.selection import InvalidSelection, parse_selection

CATALOG = Catalog(
    metrics={"net_revenue": "Revenue after returns.", "orders": "Distinct orders."},
    dimensions={"order_item__department": "Men or Women."},
    time_dimensions=["metric_time__year"],
    dimension_values={"order_item__department": ["Men", "Women"]},
    sources={"net_revenue": "fct_order_items", "orders": "fct_order_items"},
)

GOOD = {"answerable": True, "metrics": ["net_revenue"],
        "time": {"start": "2025-01-01", "end": "2025-12-31"}}


def test_context_lists_exactly_the_public_metrics():
    # Rows of the section 1 table start with | `metric_name` |
    names = re.findall(r"^\| `([a-z_]+)` \|", load_context(), flags=re.MULTILINE)
    assert sorted(names) == sorted(PUBLIC_METRICS)


def test_prompt_is_the_context_file_plus_the_generated_catalog():
    prompt = build_prompt(CATALOG, "2026-12-09")
    assert prompt.startswith(CONTEXT_FILE.read_text(encoding="utf-8").strip())
    assert "Today's date is 2026-12-09." in prompt
    assert "- order_item__department: Men or Women. Values: Men, Women" in prompt
    assert '"needs_clarification": false' in prompt


def test_clarification_is_kept_with_its_question():
    sel = parse_selection({"answerable": False, "needs_clarification": True,
                           "reason": "Which period do you mean?"}, CATALOG)
    assert sel.needs_clarification and sel.reason == "Which period do you mean?"


@pytest.mark.parametrize("data", [
    {**GOOD, "needs_clarification": True, "reason": "Which period?"},   # both answer and ask
    {"answerable": False, "needs_clarification": True},                  # no question to ask
    {"answerable": False, "needs_clarification": "yes", "reason": "x"},  # not a boolean
])
def test_bad_clarification_is_rejected(data):
    with pytest.raises(InvalidSelection):
        parse_selection(data, CATALOG)


def test_answer_shows_each_definition_and_its_table():
    sel = parse_selection({**GOOD, "metrics": ["net_revenue", "orders"]}, CATALOG)
    text = format_definitions(sel, CATALOG)
    assert "net_revenue: Revenue after returns. (source: fct_order_items)" in text
    assert "orders: Distinct orders. (source: fct_order_items)" in text
