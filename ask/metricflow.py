"""Run a validated selection through MetricFlow (`mf query`) and read the result."""
import csv
import os
import subprocess
import tempfile
from pathlib import Path

from ask.selection import Selection


def build_command(sel: Selection, csv_path: str) -> list:
    cmd = ["mf", "query", "--metrics", ",".join(sel.metrics),
           "--start-time", sel.start, "--end-time", sel.end, "--csv", csv_path]
    if sel.group_by:
        cmd += ["--group-by", ",".join(sel.group_by)]
        if sel.order_by:
            # "-" prefix: descending in MetricFlow's --order.
            cmd += ["--order", ("-" if sel.descending else "") + sel.order_by]
            if sel.limit:
                # One extra row, so the answer can say when the cut splits a tie.
                cmd += ["--limit", str(sel.limit + 1)]
        else:
            cmd += ["--order", sel.group_by[0]]
    if sel.filters:
        where = " AND ".join(
            f"{{{{ Dimension('{f['dimension']}') }}}} = '{f['value']}'" for f in sel.filters
        )
        cmd += ["--where", where]
    return cmd


def run_query(sel: Selection, dbt_project_dir: str) -> list:
    """Return the result rows as a list of dicts."""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = str(Path(tmp) / "result.csv")
        # PYTHONIOENCODING: mf prints emoji; on Windows a piped stdout is not UTF-8.
        env = {**os.environ, "DBT_PROFILES_DIR": ".", "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(
            build_command(sel, csv_path), cwd=dbt_project_dir, env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0 or not Path(csv_path).exists():
            raise RuntimeError(f"mf query failed:\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}")
        with open(csv_path, newline="", encoding="utf-8") as fh:
            return [row for row in csv.DictReader(fh) if any(row.values())]