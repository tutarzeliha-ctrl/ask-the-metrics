"""Offline tests: the validator must reject anything outside the catalog."""
import pytest

from ask.catalog import Catalog
from ask.metricflow import build_command
from ask.selection import InvalidSelection, parse_selection

CATALOG = Catalog(
    metrics={"net_revenue": "", "gross_margin": "", "orders": ""},
    dimensions={"order_item__department": "", "order_item__category": ""},
    time_dimensions=["metric_time__month", "metric_time__year"],
)

GOOD = {"answerable": True, "metrics": ["net_revenue"],
        "time": {"start": "2025-01-01", "end": "2025-12-31"}}


def test_valid_selection():
    sel = parse_selection(GOOD, CATALOG)
    assert sel.metrics == ["net_revenue"] and sel.end == "2025-12-31"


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