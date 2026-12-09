"""Write ask/dimension_values.json: the values each categorical dimension can take.

    python -m ask.refresh_values

Runs one `mf query` per dimension, grouped by that dimension over all dates, and
keeps the values that have sales. gross_revenue is used because it excludes
cancelled items (as every metric does) but keeps returned ones, so "Returned" is
still a valid status.

The file is committed: when a new category appears in the data, it shows up as a
diff to review, not as a silent change in what the assistant accepts.
"""
import csv
import json
import os
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from ask.catalog import VALUES_FILE, load_catalog
from ask.selection import SAFE_VALUE

METRIC = "gross_revenue"


def query_values(dimension: str, dbt_project_dir: str) -> list:
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = str(Path(tmp) / "values.csv")
        cmd = ["mf", "query", "--metrics", METRIC, "--group-by", dimension, "--csv", csv_path]
        env = {**os.environ, "DBT_PROFILES_DIR": ".", "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(cmd, cwd=dbt_project_dir, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0 or not Path(csv_path).exists():
            raise RuntimeError(f"mf query failed for {dimension}:\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}")
        with open(csv_path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    if not rows:
        raise RuntimeError(f"mf query returned no rows for {dimension}")
    column = next(k for k in rows[0] if k != METRIC)
    return sorted({r[column] for r in rows if r[column]})


def main() -> None:
    load_dotenv()
    dbt_dir = os.environ["DBT_PROJECT_DIR"]
    catalog = load_catalog(dbt_dir, with_values=False)
    values = {}
    for dim in catalog.dimensions:
        values[dim] = query_values(dim, dbt_dir)
        unsafe = [v for v in values[dim] if not SAFE_VALUE.match(v) or "'" in v]
        print(f"{dim}: {len(values[dim])} values")
        if unsafe:
            print(f"  WARNING: these values can never be used as filters: {unsafe}")
    VALUES_FILE.write_text(
        json.dumps({"refreshed_at": date.today().isoformat(), "metric": METRIC,
                    "values": values}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Saved {VALUES_FILE}")


if __name__ == "__main__":
    main()
