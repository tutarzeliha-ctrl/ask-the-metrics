"""Ask the model for a selection. The model sees the catalog, never the data."""
import json
import os

from groq import Groq

from ask.catalog import Catalog

SYSTEM_PROMPT = """You turn a business question into a selection of predefined metrics.
You never write SQL and never state numbers.

Metrics (choose only from these names):
{metrics}

Dimensions you may group or filter by:
{dimensions}

Time grains you may group by: {time_dimensions}

Rules:
- "Revenue" or "sales" with no qualifier means net_revenue. "Before returns" means gross_revenue.
- Every answerable question needs a time range. A year means YYYY-01-01 to YYYY-12-31.
- If the question needs data these metrics do not contain (for example marketing
  spend, profit after all costs, customers, traffic), set "answerable" to false and
  explain why in "reason". Do not choose the closest metric instead.

Reply with one JSON object only, in this form:
{{"answerable": true, "metrics": ["net_revenue"],
  "time": {{"start": "2025-01-01", "end": "2025-12-31"}},
  "group_by": [], "filters": [{{"dimension": "...", "value": "..."}}],
  "reason": "one short sentence"}}"""


def build_prompt(catalog: Catalog) -> str:
    metrics = "\n".join(f"- {name}: {desc}" for name, desc in catalog.metrics.items())
    dimensions = "\n".join(f"- {name}: {desc}" for name, desc in catalog.dimensions.items())
    return SYSTEM_PROMPT.format(
        metrics=metrics, dimensions=dimensions,
        time_dimensions=", ".join(catalog.time_dimensions),
    )


def ask_model(question: str, catalog: Catalog) -> dict:
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    response = client.chat.completions.create(
        model=os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
        messages=[
            {"role": "system", "content": build_prompt(catalog)},
            {"role": "user", "content": question},
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )
    return json.loads(response.choices[0].message.content)