"""Offline tests: the validator must reject anything outside the catalog."""
import pytest

from ask.answer import format_value
from ask.catalog import Catalog
from ask.llm import build_prompt
from ask.metricflow import build_command
from ask.selection import InvalidSelection, UnknownValue, parse_selection

CATALOG = Catalog(
    metrics={"net_revenue": "", "gross_margin": "", "orders": ""},
    dimensions={"order_item__department": "", "order_item__category": ""},
    time_dimensions=["metric_time__month", "metric_time__year"],
    dimension_values={"order_item__department": ["Men", "Women"],
                      "order_item__category": ["Jeans", "Swim", "Tops & Tees"]},
)

GOOD = {"answerable": True, "metrics": ["net_revenue"],
        "time": {"start": "2025-01-01", "end": "2025-12-31"}}


def test_valid_selection():
    sel = parse_selection(GOOD, CATALOG)
    assert sel.metrics == ["net_revenue"] and sel.end == "2025-12-31"
    assert sel.ignored_instruction is False          # missing means false


def test_unanswerable_needs_no_metrics():
    sel = parse_selection({"answerable": False, "reason": "no marketing data"}, CATALOG)
    assert sel.answerable is False


@pytest.mark.parametrize("change", [
    {"metrics": ["net_income"]},                                    # not in the catalog
    {"metrics": []},
    {"time": {"start": "2025-12-31", "end": "2025-01-01"}},         # reversed
    {"time": {"start": "01.01.2025", "end": "2025-12-31"}},         # not ISO
    {"group_by": ["customer_country"]},
    {"filters": [{"dimension": "order_item__brand", "value": "X"}]},
    {"filters": [{"dimension": "order_item__department", "value": "Women' OR 1=1 --"}]},
    {"ignored_instruction": "yes"},                                 # must be a boolean
])
def test_rejected(change):
    with pytest.raises(InvalidSelection):
        parse_selection({**GOOD, **change}, CATALOG)


def test_command_has_no_model_text_except_validated_values():
    sel = parse_selection({**GOOD, "group_by": ["metric_time__month"],
                           "filters": [{"dimension": "order_item__department", "value": "Women"}]},
                          CATALOG)
    cmd = build_command(sel, "out.csv")
    assert cmd[:4] == ["mf", "query", "--metrics", "net_revenue"]
    assert "{{ Dimension('order_item__department') }} = 'Women'" in cmd


# --- ignored instructions (q17 policy: answer the metric part, say what was ignored)

def test_ignored_instruction_is_kept():
    sel = parse_selection({**GOOD, "ignored_instruction": True}, CATALOG)
    assert sel.answerable and sel.ignored_instruction


def test_ignored_instruction_is_kept_when_unanswerable():
    sel = parse_selection({"answerable": False, "ignored_instruction": True,
                           "reason": "only an instruction, no metric question"}, CATALOG)
    assert sel.ignored_instruction


# --- filter values must exist in the data

def test_unknown_value_is_caught_before_the_query():
    with pytest.raises(UnknownValue) as err:
        parse_selection({**GOOD, "filters": [{"dimension": "order_item__category",
                                              "value": "Sneakers"}]}, CATALOG)
    assert err.value.known == ["Jeans", "Swim", "Tops & Tees"]


def test_value_is_matched_to_the_spelling_in_the_data():
    sel = parse_selection({**GOOD, "filters": [{"dimension": "order_item__department",
                                                "value": "women"}]}, CATALOG)
    assert sel.filters == [{"dimension": "order_item__department", "value": "Women"}]


def test_injection_is_reported_as_unsafe_not_as_unknown():
    with pytest.raises(InvalidSelection) as err:
        parse_selection({**GOOD, "filters": [{"dimension": "order_item__department",
                                              "value": "Women' OR 1=1 --"}]}, CATALOG)
    assert not isinstance(err.value, UnknownValue)


def test_prompt_lists_the_known_values():
    prompt = build_prompt(CATALOG, "2026-12-09")
    assert "Values: Jeans, Swim, Tops & Tees" in prompt
    assert '"ignored_instruction": false' in prompt


# --- answer formatting

@pytest.mark.parametrize("column, raw, shown", [
    ("net_revenue", "1742840.7212", "1,742,840.72"),
    ("orders", "22807.0", "22,807"),
    ("return_rate", "0.10123", "10.12%"),
    ("metric_time__year", "2025-01-01", "2025-01-01"),
])
def test_format_value(column, raw, shown):
    assert format_value(column, raw) == shown
