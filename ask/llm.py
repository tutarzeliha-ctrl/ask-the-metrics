"""Ask the model for a selection. The model sees the rules and the catalog, never the data.

The instructions are METRICS_CONTEXT.md at the repository root, sent whole. After it
comes a part generated on every call: the metric names, dimensions with their values
and time grains read from the semantic layer, and today's date. Rules live in the
markdown file; names and values come from the semantic layer, so neither is copied by
hand into the other.
"""
import json
import os
import time
from pathlib import Path

from groq import BadRequestError, Groq, RateLimitError

from ask.catalog import Catalog

CONTEXT_FILE = Path(__file__).resolve().parent.parent / "METRICS_CONTEXT.md"

CATALOG_PART = """
## Catalog (generated from the semantic layer)

Metrics (choose only from these names):
{metrics}

Dimensions you may group or filter by, with the values they can take:
{dimensions}

Time grains you may group by: {time_dimensions}

Today's date is {today}.

## Reply format

Reply with one JSON object only, in this form:
{{"answerable": true, "metrics": ["net_revenue"],
  "time": {{"start": "2025-01-01", "end": "2025-12-31"}},
  "group_by": [], "filters": [{{"dimension": "...", "value": "..."}}],
  "order_by": null, "descending": true, "limit": null,
  "ignored_instruction": false, "needs_clarification": false,
  "reason": "one short sentence"}}

When `needs_clarification` is true, `answerable` is false and `reason` is the question
to ask the user. `order_by`, `descending` and `limit` are only for rankings (rule 4);
otherwise leave them as shown."""

MAX_ATTEMPTS = 5
# Groq checks JSON mode on its side and answers 400 json_validate_failed when the
# model's output is not valid JSON. The same question usually works on a new try.
JSON_ATTEMPTS = 3


class ModelOutputError(ValueError):
    """The model returned invalid JSON or no text at all, even after JSON_ATTEMPTS tries."""


def load_context(path: Path = CONTEXT_FILE) -> str:
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: the model's rules live there.")
    return path.read_text(encoding="utf-8").strip()


def build_prompt(catalog: Catalog, today: str, context: str | None = None) -> str:
    metrics = "\n".join(f"- {name}: {desc}" for name, desc in catalog.metrics.items())
    dim_lines = []
    for name, desc in catalog.dimensions.items():
        line = f"- {name}: {desc}".rstrip()
        values = catalog.dimension_values.get(name)
        if values:
            line += f" Values: {', '.join(values)}"
        dim_lines.append(line)
    generated = CATALOG_PART.format(
        metrics=metrics, dimensions="\n".join(dim_lines),
        time_dimensions=", ".join(catalog.time_dimensions), today=today,
    )
    return (context if context is not None else load_context()) + "\n" + generated


def retry_delay(err: RateLimitError, attempt: int) -> float:
    """Seconds to wait after a 429: the server's retry-after if it sends one,
    otherwise 2, 4, 8, 16 seconds."""
    try:
        return float(err.response.headers.get("retry-after")) + 0.5
    except (TypeError, ValueError, AttributeError):
        return 2.0 * 2 ** attempt


def is_json_failure(err: BadRequestError) -> bool:
    body = getattr(err, "body", None)
    if isinstance(body, dict):
        body = body.get("error", body)
        if isinstance(body, dict) and body.get("code") == "json_validate_failed":
            return True
    return "json_validate_failed" in str(err)


def call_usage(response, seconds: float) -> dict:
    """Tokens and duration of one API call; tokens are None if the API sent no usage."""
    u = getattr(response, "usage", None)
    return {"prompt_tokens": getattr(u, "prompt_tokens", None),
            "completion_tokens": getattr(u, "completion_tokens", None),
            "seconds": round(seconds, 3)}


def ask_model(question: str, catalog: Catalog, today: str, model: str | None = None,
              json_retries: list | None = None, usage: list | None = None) -> dict:
    """today: ISO date the model resolves relative periods against. The eval passes a
    fixed date so relative questions have one correct answer on any day.

    json_retries: if given, one entry is appended for every bad reply that was retried,
    "json_validate_failed" or "empty_content", so the eval can report how often each
    happened.

    usage: if given, one entry is appended for every reply the API returned (retries
    included, because they are billed too): prompt and completion tokens from the
    API's `usage` field, and the seconds the call took. Waits after a 429 are not
    counted, so the seconds measure the model, not the rate limit."""
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    prompt = build_prompt(catalog, today)
    rate_limited = json_failures = 0   # counted separately: two different problems
    while True:
        cause: Exception | None = None
        try:
            started = time.perf_counter()
            response = client.chat.completions.create(
                model=model or os.environ["GROQ_MODEL"],
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": question},
                ],
                response_format={"type": "json_object"},
                temperature=0,
            )
            if usage is not None:
                usage.append(call_usage(response, time.perf_counter() - started))
            content = response.choices[0].message.content
            if content:
                return json.loads(content)
            # No text at all (None or ""): treated like invalid JSON, a retryable bad reply.
            reason = "empty_content"
        except RateLimitError as err:
            if rate_limited == MAX_ATTEMPTS - 1:
                raise
            time.sleep(retry_delay(err, rate_limited))
            rate_limited += 1
            continue
        except BadRequestError as err:
            if not is_json_failure(err):
                raise
            reason, cause = "json_validate_failed", err
        # Empty replies and invalid JSON share one budget of JSON_ATTEMPTS.
        json_failures += 1
        if json_failures >= JSON_ATTEMPTS:
            raise ModelOutputError(
                f"the model returned no valid JSON {JSON_ATTEMPTS} times") from cause
        if json_retries is not None:
            json_retries.append(reason)
