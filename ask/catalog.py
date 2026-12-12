"""The metrics and dimensions the model may choose from.

Read from the semantic manifest that `dbt parse` writes in ecom-elt-platform, so
the catalog always matches the metric definitions; nothing is copied by hand.

The values each dimension can take (categories, departments, statuses) come from
ask/dimension_values.json, written by `python -m ask.refresh_values`.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

# Metrics the assistant may answer with. items_sold and returned_items exist only
# as building blocks for return_rate.
PUBLIC_METRICS = [
    "net_revenue",
    "gross_revenue",
    "orders",
    "gross_margin",
    "average_order_value",
    "return_rate",
]

TIME_GRAINS = ["day", "week", "month", "quarter", "year"]

VALUES_FILE = Path(__file__).parent / "dimension_values.json"


@dataclass
class Catalog:
    metrics: dict          # name -> description
    dimensions: dict       # e.g. "order_item__category" -> description
    time_dimensions: list  # e.g. "metric_time__month"
    dimension_values: dict = field(default_factory=dict)  # dimension -> known values
    sources: dict = field(default_factory=dict)  # metric -> table it is computed from


def load_dimension_values(dimensions) -> dict:
    if not VALUES_FILE.exists():
        raise FileNotFoundError(
            f"{VALUES_FILE} not found. Run `python -m ask.refresh_values` first."
        )
    values = json.loads(VALUES_FILE.read_text(encoding="utf-8"))["values"]
    missing = set(dimensions) - set(values)
    if missing:
        raise ValueError(
            f"No known values for {sorted(missing)}. Run `python -m ask.refresh_values`."
        )
    return {dim: values[dim] for dim in dimensions}


def metric_sources(manifest: dict, names) -> dict:
    """metric -> the table it is computed from, followed through ratio metrics
    (numerator/denominator) down to the measure's semantic model."""
    measure_table = {
        measure["name"]: model["node_relation"]["alias"]
        for model in manifest["semantic_models"]
        for measure in model["measures"]
    }
    by_name = {m["name"]: m for m in manifest["metrics"]}

    def tables(name):
        params = by_name[name]["type_params"]
        if params.get("measure"):
            return {measure_table[params["measure"]["name"]]}
        found = set()
        for part in ("numerator", "denominator"):
            if params.get(part):
                found |= tables(params[part]["name"])
        return found

    return {name: ", ".join(sorted(tables(name))) for name in names}


def load_catalog(dbt_project_dir: str, with_values: bool = True) -> Catalog:
    path = Path(dbt_project_dir) / "target" / "semantic_manifest.json"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Run `dbt parse` in {dbt_project_dir} first."
        )
    manifest = json.loads(path.read_text(encoding="utf-8"))

    metrics = {
        m["name"]: " ".join((m.get("description") or "").split())
        for m in manifest["metrics"]
        if m["name"] in PUBLIC_METRICS
    }
    missing = set(PUBLIC_METRICS) - set(metrics)
    if missing:
        raise ValueError(f"Metrics missing from the semantic manifest: {sorted(missing)}")

    dimensions = {}
    for model in manifest["semantic_models"]:
        primary = next(e["name"] for e in model["entities"] if e["type"] == "primary")
        for dim in model["dimensions"]:
            if dim["type"] == "categorical":
                dimensions[f"{primary}__{dim['name']}"] = dim.get("description") or ""

    time_dimensions = [f"metric_time__{grain}" for grain in TIME_GRAINS]
    values = load_dimension_values(dimensions) if with_values else {}
    return Catalog(metrics=metrics, dimensions=dimensions,
                   time_dimensions=time_dimensions, dimension_values=values,
                   sources=metric_sources(manifest, metrics))
