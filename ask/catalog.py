"""The metrics and dimensions the model may choose from.

Read from the semantic manifest that `dbt parse` writes in ecom-elt-platform, so
the catalog always matches the metric definitions; nothing is copied by hand.
"""
import json
from dataclasses import dataclass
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


@dataclass
class Catalog:
    metrics: dict          # name -> description
    dimensions: dict       # e.g. "order_item__category" -> description
    time_dimensions: list  # e.g. "metric_time__month"


def load_catalog(dbt_project_dir: str) -> Catalog:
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
    return Catalog(metrics=metrics, dimensions=dimensions, time_dimensions=time_dimensions)