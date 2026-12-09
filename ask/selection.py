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


@dataclass
class Selection:
    answerable: bool
    metrics: list = field(default_factory=list)
    start: str | None = None
    end: str | None = None
    group_by: list = field(default_factory=list)
    filters: list = field(default_factory=list)   # [{"dimension": ..., "value": ...}]
    reason: str = ""


class InvalidSelection(ValueError):
    pass


def parse_selection(data: dict, catalog: Catalog) -> Selection:
    """Turn the model's JSON into a Selection, or raise InvalidSelection."""
    if not isinstance(data, dict):
        raise InvalidSelection("output is not a JSON object")

    answerable = data.get("answerable")
    if not isinstance(answerable, bool):
        raise InvalidSelection("'answerable' must be true or false")
    reason = str(data.get("reason", ""))[:300]
    if not answerable:
        return Selection(answerable=False, reason=reason)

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
    except (KeyError, ValueError):
        raise InvalidSelection("'time' must have ISO dates 'start' and 'end'")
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
        if not SAFE_VALUE.match(value) or "'" in value:
            raise InvalidSelection(f"filter value not allowed: {value!r}")
        filters.append({"dimension": dim, "value": value})

    return Selection(
        answerable=True,
        metrics=list(metrics),
        start=start.isoformat(),
        end=end.isoformat(),
        group_by=list(group_by),
        filters=filters,
        reason=reason,
    )