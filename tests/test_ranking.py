"""Offline tests for rankings: the model names the order and the limit, the validator
checks them, MetricFlow sorts and cuts."""
import pytest

from ask.answer import cut_ranking, format_answer
from ask.catalog import Catalog
from ask.llm import build_prompt
from ask.metricflow import build_command
from ask.selection import MAX_LIMIT, InvalidSelection, parse_selection

CATALOG = Catalog(
    metrics={"net_revenue": "", "return_rate": "", "orders": ""},
    dimensions={"order_item__department": "", "order_item__category": ""},
    time_dimensions=["metric_time__month", "metric_time__year"],
    dimension_values={"order_item__department": ["Men", "Women"],
                      "order_item__category": ["Jeans", "Swim", "Tops & Tees"]},
)

TOP_5 = {"answerable": True, "metrics": ["net_revenue"],
         "time": {"start": "2025-01-01", "end": "2025-12-31"},
         "group_by": ["order_item__category"],
         "order_by": "net_revenue", "descending": True, "limit": 5}


def test_top_n_is_parsed():
    sel = parse_selection(TOP_5, CATALOG)
    assert (sel.order_by, sel.descending, sel.limit) == ("net_revenue", True, 5)


def test_plain_question_has_no_ranking():
    plain = {k: v for k, v in TOP_5.items() if k not in ("order_by", "descending", "limit")}
    sel = parse_selection(plain, CATALOG)
    assert sel.order_by is None and sel.limit is None and sel.descending is True


def test_null_and_empty_order_by_mean_no_ranking():
    for value in (None, ""):
        sel = parse_selection({**TOP_5, "order_by": value, "limit": None}, CATALOG)
        assert sel.order_by is None


def test_direction_is_ignored_when_there_is_no_ranking():
    # gpt-oss-20b wrote a non-boolean "descending" on plain questions (q02, q16,
    # 2026-12-14); the validator rejected them although the direction is unused there.
    for value in (None, "", "yes"):
        sel = parse_selection({**TOP_5, "order_by": None, "limit": None,
                               "descending": value}, CATALOG)
        assert sel.order_by is None and sel.descending is True


def test_ranking_needs_a_real_direction():
    with pytest.raises(InvalidSelection):
        parse_selection({**TOP_5, "descending": None}, CATALOG)


def test_full_sorted_list_needs_no_limit():
    sel = parse_selection({**TOP_5, "limit": None}, CATALOG)
    assert sel.order_by == "net_revenue" and sel.limit is None


@pytest.mark.parametrize("change", [
    {"order_by": "gross_margin"},                     # not among the selected metrics
    {"order_by": "order_item__category"},             # a dimension, not a metric
    {"order_by": None},                               # a limit without an order
    {"limit": 0},
    {"limit": MAX_LIMIT + 1},
    {"limit": "5"},                                   # must be a number, not text
    {"limit": 2.5},
    {"limit": True},                                  # a boolean is not a limit
    {"descending": "yes"},
    {"group_by": []},                                 # a ranking of what?
    {"group_by": ["metric_time__month", "order_item__category"]},   # top N per month
])
def test_bad_ranking_is_rejected(change):
    with pytest.raises(InvalidSelection):
        parse_selection({**TOP_5, **change}, CATALOG)


def test_top_n_per_group_is_rejected_with_a_reason():
    with pytest.raises(InvalidSelection, match="within each group"):
        parse_selection({**TOP_5, "group_by": ["metric_time__month",
                                               "order_item__category"]}, CATALOG)


def test_command_sorts_descending_and_asks_one_extra_row():
    cmd = build_command(parse_selection(TOP_5, CATALOG), "out.csv")
    assert cmd[cmd.index("--order") + 1] == "-net_revenue"
    assert cmd[cmd.index("--limit") + 1] == "6"


def test_command_sorts_ascending_for_lowest():
    sel = parse_selection({**TOP_5, "metrics": ["return_rate"], "order_by": "return_rate",
                           "descending": False, "limit": 1}, CATALOG)
    cmd = build_command(sel, "out.csv")
    assert cmd[cmd.index("--order") + 1] == "return_rate"
    assert cmd[cmd.index("--limit") + 1] == "2"


def test_command_without_ranking_keeps_the_group_order_and_no_limit():
    sel = parse_selection({**TOP_5, "order_by": None, "limit": None}, CATALOG)
    cmd = build_command(sel, "out.csv")
    assert cmd[cmd.index("--order") + 1] == "order_item__category"
    assert "--limit" not in cmd


def rows(*pairs):
    return [{"order_item__category": c, "net_revenue": v} for c, v in pairs]


def test_cut_keeps_the_limit_and_reports_no_tie():
    sel = parse_selection({**TOP_5, "limit": 2}, CATALOG)
    kept, note = cut_ranking(sel, rows(("Jeans", "300.0"), ("Swim", "200.0"), ("Tops & Tees", "100.0")))
    assert [r["order_item__category"] for r in kept] == ["Jeans", "Swim"]
    assert note == ""


def test_cut_reports_a_tie_at_the_limit():
    sel = parse_selection({**TOP_5, "limit": 1}, CATALOG)
    kept, note = cut_ranking(sel, rows(("Jeans", "300.0"), ("Swim", "300.0")))
    assert len(kept) == 1
    assert "Swim has the same net_revenue as Jeans" in note


def test_answer_says_how_it_was_ranked():
    sel = parse_selection(TOP_5, CATALOG)
    assert "ranked by net_revenue, highest first, top 5" in format_answer(sel, [])


def test_prompt_shows_the_ranking_fields():
    prompt = build_prompt(CATALOG, "2026-12-09", context="rules")
    assert '"order_by": null, "descending": true, "limit": null' in prompt
