# ask-the-metrics

Ask questions about e-commerce metrics in plain English. An LLM turns the question into a **selection** from metrics defined once in dbt (MetricFlow); it never writes SQL and never states a number. Every answer is scored against an eval set.

The metrics live in [ecom-elt-platform](https://github.com/tutarzeliha-ctrl/ecom-elt-platform) (v0.5): `net_revenue`, `gross_revenue`, `orders`, `gross_margin`, `average_order_value`, `return_rate`, on the public thelook_ecommerce data in BigQuery.

## How a question is answered

1. The model (Groq) sees the metric catalog, read from ecom-elt-platform's semantic manifest, and returns JSON: answerable or not, metrics, time range, group-by, filters.
2. `ask/selection.py` validates it: unknown metrics, dimensions or filter values are rejected, not repaired.
3. MetricFlow compiles the selection to SQL and runs it on BigQuery.
4. The answer is built by code from the query result. The model's text never contains the number.

If the question needs data that does not exist (marketing spend, net income), the correct answer is a refusal, and the eval set checks for it.

## Eval set

`evals/questions.yaml`: 12 questions in five categories (simple, default wording, grouping, filter, unanswerable). Each stores the **correct selection, not a number**: thelook is regenerated daily, so stored numbers would go stale. The runner scores the model's selection field by field, and when it differs, runs both selections through MetricFlow on today's data to see whether the result still matches.

Results: not measured yet.

## Run (Windows PowerShell)

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # fill in GROQ_API_KEY; never commit .env
python -m pytest -q           # offline validator tests
python -m ask.answer "What was our net revenue in 2025?"
python -m evals.run_eval
```

`DBT_PROJECT_DIR` must point at ecom-elt-platform's `dbt` folder after `dbt parse`, with Google Cloud credentials that can impersonate `dbt-runner`.