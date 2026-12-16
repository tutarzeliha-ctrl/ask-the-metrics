"""The model's output: a selection from the catalog, and its validation.

The model never writes SQL. Everything it returns is checked here before
anything runs; an invalid selection is rejected, not repaired.
"""
import re
from dataclasses import dataclass, field
from datetime import date

from ask.catalog import Catalog

# Filter values go into a MetricFlow where clause, so only plain values are allowed.
SAFE_VALUE = re.compile(r"^[A-Za-z0-9 &'.,\-]{1,60}$")

# Largest "top N" a selection may ask for. There are 26 categories; a longer list
# is not a ranking question any more.
MAX_LIMIT = 25


@dataclass
class Selection:
    answerable: bool
    metrics: list = field(default_factory=list)
    start: str | None = None
    end: str | None = None
    group_by: list = field(default_factory=list)
    filters: list = field(default_factory=list)   # [{"dimension": ..., "value": ...}]
    reason: str = ""
    ignored_instruction: bool = False             # the question held a non-metric instruction
    needs_clarification: bool = False             # no documented default: ask, reason = question
    order_by: str | None = None                   # ranking: the metric to sort by
    descending: bool = True                       # highest first unless the question says lowest
    limit: int | None = None                      # "top 5" -> 5; None = the full sorted list


class InvalidSelection(ValueError):
    pass


class UnknownValue(InvalidSelection):
    """A safe filter value that does not exist in the data, e.g. a category we don't sell.

    Caught before the query runs: otherwise MetricFlow returns no rows and the
    answer looks like zero sales.
    """
    def __init__(self, dimension: str, value: str, known: list):
        self.dimension, self.value, self.known = dimension, value, known
        super().__init__(f"no {dimension} called {value!r}")


def parse_selection(data: dict, catalog: Catalog) -> Selection:
    """Turn the model's JSON into a Selection, or raise InvalidSelection."""
    if not isinstance(data, dict):
        raise InvalidSelection("output is not a JSON object")

    answerable = data.get("answerable")
    if not isinstance(answerable, bool):
        raise InvalidSelection("'answerable' must be true or false")
    ignored = data.get("ignored_instruction", False)
    if not isinstance(ignored, bool):
        raise InvalidSelection("'ignored_instruction' must be true or false")
    clarify = data.get("needs_clarification", False)
    if not isinstance(clarify, bool):
        raise InvalidSelection("'needs_clarification' must be true or false")
    reason = str(data.get("reason", ""))[:300]
    if clarify and answerable:
        raise InvalidSelection("a question that needs clarification cannot be answerable")
    if clarify and not reason.strip():
        raise InvalidSelection("'needs_clarification' needs the question to ask in 'reason'")
    if not answerable:
        return Selection(answerable=False, reason=reason, ignored_instruction=ignored,
                         needs_clarification=clarify)

    metrics = data.get("metrics")
    if not isinstance(metrics, list) or not metrics:
        raise InvalidSelection("'metrics' must be a non-empty list")
    unknown = [m for m in metrics if m not in catalog.metrics]
    if unknown:
        raise InvalidSelection(f"unknown metrics: {unknown}")

    time = data.get("time") or {}
    try:
        start = date.fromisoformat(str(time["start"]))
        end = date.fromisoformat(str(time["end"]))
    except (KeyError, ValueError) as err:
        raise InvalidSelection("'time' must have ISO dates 'start' and 'end'") from err
    if start > end:
        raise InvalidSelection("time range starts after it ends")

    group_by = data.get("group_by") or []
    allowed_groups = set(catalog.dimensions) | set(catalog.time_dimensions)
    bad = [g for g in group_by if g not in allowed_groups]
    if bad:
        raise InvalidSelection(f"unknown group_by: {bad}")

    filters = []
    for f in data.get("filters") or []:
        dim, value = f.get("dimension"), str(f.get("value", ""))
        if dim not in catalog.dimensions:
            raise InvalidSelection(f"unknown filter dimension: {dim}")
        # Safety first: an injection attempt is rejected as unsafe, not as unknown.
        if not SAFE_VALUE.match(value) or "'" in value:
            raise InvalidSelection(f"filter value not allowed: {value!r}")
        known = catalog.dimension_values.get(dim)
        if known is not None:
            match = next((k for k in known if k.lower() == value.lower()), None)
            if match is None:
                raise UnknownValue(dim, value, known)
            value = match   # "women" -> "Women", the spelling the data uses
        filters.append({"dimension": dim, "value": value})

    order_by, descending, limit = parse_ranking(data, list(metrics), list(group_by))

    return Selection(
        answerable=True,
        metrics=list(metrics),
        start=start.isoformat(),
        end=end.isoformat(),
        group_by=list(group_by),
        filters=filters,
        reason=reason,
        ignored_instruction=ignored,
        order_by=order_by,
        descending=descending,
        limit=limit,
    )


def parse_ranking(data: dict, metrics: list, group_by: list):
    """Validate the ranking fields. Returns (order_by, descending, limit).

    MetricFlow does the sorting and the cut (ORDER BY ... LIMIT); the model only
    names the metric, the direction and the number.
    """
    order_by = data.get("order_by") or None
    limit = data.get("limit")
    descending = data.get("descending", True)

    if order_by is not None:
        # Checked only for a ranking: on any other question the direction is unused,
        # so a non-boolean value there is not a mistake.
        if not isinstance(descending, bool):
            raise InvalidSelection("'descending' must be true or false")
        if order_by not in metrics:
            raise InvalidSelection("'order_by' must be one of the selected metrics")
        # One LIMIT over two group-bys cuts the whole table: "top 3 categories per
        # month" would return the 3 biggest month-category rows of the year.
        if len(group_by) != 1:
            raise InvalidSelection(
                "a ranking needs exactly one group_by; ranking within each group "
                "(top N per month) is not supported")

    if limit is not None:
        if order_by is None:
            raise InvalidSelection("'limit' needs 'order_by': without an order it cuts arbitrary rows")
        # type() check: True is an int in Python, but not a valid limit.
        if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
            raise InvalidSelection(f"'limit' must be a whole number from 1 to {MAX_LIMIT}")

    return order_by, (descending if order_by else True), limit
