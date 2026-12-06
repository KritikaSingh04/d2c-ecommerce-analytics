"""Ask the Data: turn a plain-English business question into BigQuery SQL with Gemini.

Flow for every question:
  1. Gemini writes one SELECT query, using a schema description and business rules.
  2. The query is checked: SELECT/WITH only, one statement, only approved tables.
  3. BigQuery dry-runs it (catches errors, confirms it only reads data).
  4. If a check fails, the error goes back to Gemini for one correction attempt.
  5. The query runs with a cost cap and a row limit.
"""
import os
import re
import sys
import time
from dataclasses import dataclass, field

import pandas as pd
from dotenv import load_dotenv
from google import genai
from google.cloud import bigquery
from google.genai import errors, types

load_dotenv()

GCP_PROJECT = os.environ.get("GCP_PROJECT", "ecommerce-analytics-516813")
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
DATASET = "olist_analytics"
MAX_ROWS = 1000
MAX_BYTES_BILLED = 1_000_000_000  # 1 GB safety cap per query

# Only the modelled tables are exposed to the assistant (not raw or staging).
TABLE_DESCRIPTIONS = {
    "fct_orders": "One row per order. Value, customer, delivery performance, "
                  "and customer_order_number (1 = the customer's first valid order).",
    "fct_order_items": "One row per product line in an order, with its category and price.",
    "dim_customers": "One row per real customer (customer_unique_id), valid orders only. "
                     "cohort_month = month of first purchase.",
    "mart_monthly_kpis": "One row per month, Jan 2017 to Aug 2018: orders, customers, gmv, aov, "
                         "first/repeat orders, delivery metrics. Rates are ratios (0.03 = 3%).",
    "mart_cohort_retention": "Cohort retention: share of each first-purchase-month cohort that "
                             "ordered again N months later. retention_rate is a ratio.",
    "mart_category_performance": "One row per product category: revenue, orders, customers, and "
                                 "repeat_customer_rate of customers whose first order was in it (ratio).",
}
ALLOWED_TABLES = set(TABLE_DESCRIPTIONS)

BUSINESS_RULES = """\
- Data is a Brazilian e-commerce marketplace (Olist), 2016 to 2018. Money is in Brazilian reais (R$).
- "Valid" orders exclude cancelled and unavailable orders. Unless the user says otherwise,
  filter with is_valid_order = TRUE for any order, revenue, GMV or customer metric.
- GMV / revenue per order = order_value (items + freight) in fct_orders.
  Product or category revenue = SUM(price) in fct_order_items.
- Count customers with customer_unique_id, never customer_id.
- Category names are lowercase English with underscores, e.g. 'health_beauty', 'bed_bath_table'.
- Months are DATE values on the first of the month, e.g. DATE '2017-11-01'.
- When the user asks for a percentage, multiply ratios by 100.
- Prefer the mart_ tables when they directly answer the question."""

FEW_SHOT = """\
Q: What was the GMV in March 2018?
```sql
SELECT gmv FROM olist_analytics.mart_monthly_kpis WHERE order_month = DATE '2018-03-01'
```
Explanation: Takes March 2018 from the monthly KPI table.

Q: How many customers bought in the bed_bath_table category?
```sql
SELECT COUNT(DISTINCT customer_unique_id) AS customers
FROM olist_analytics.fct_order_items
WHERE category = 'bed_bath_table' AND is_valid_order
```
Explanation: Counts distinct real customers with a valid order containing that category."""

FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|CREATE|ALTER|TRUNCATE|GRANT|REVOKE|EXPORT|LOAD|CALL|EXECUTE|DECLARE|SET)\b",
    re.IGNORECASE,
)
TABLE_REF = re.compile(r"\b(?:FROM|JOIN)\s+`?([\w\-.]+)`?", re.IGNORECASE)


@dataclass
class Answer:
    question: str
    model: str
    sql: str | None = None
    explanation: str = ""
    summary: str = ""
    data: pd.DataFrame | None = None
    error: str | None = None
    attempts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    bytes_processed: int = 0
    seconds: float = 0.0
    log: list[str] = field(default_factory=list)


def get_bq_client() -> bigquery.Client:
    return bigquery.Client(project=GCP_PROJECT)


def build_schema_text(client: bigquery.Client) -> str:
    """Read the real column names and types from BigQuery so the prompt is always accurate."""
    tables = ", ".join(f"'{t}'" for t in sorted(ALLOWED_TABLES))
    rows = client.query(
        f"SELECT table_name, column_name, data_type "
        f"FROM `{GCP_PROJECT}.{DATASET}.INFORMATION_SCHEMA.COLUMNS` "
        f"WHERE table_name IN ({tables}) ORDER BY table_name, ordinal_position"
    ).result()
    columns: dict[str, list[str]] = {}
    for r in rows:
        if r.table_name in ALLOWED_TABLES:
            columns.setdefault(r.table_name, []).append(f"{r.column_name} {r.data_type}")
    missing = ALLOWED_TABLES - set(columns)
    if missing:
        raise RuntimeError(f"Tables not found in {DATASET}: {sorted(missing)}. Run run_transforms.py first.")
    parts = []
    for table in sorted(columns):
        parts.append(f"olist_analytics.{table}: {TABLE_DESCRIPTIONS[table]}\n  "
                     + ", ".join(columns[table]))
    return "\n".join(parts)


def system_prompt(schema_text: str) -> str:
    return f"""You are a senior analytics engineer who writes BigQuery Standard SQL.
Answer the user's business question with exactly ONE read-only SELECT query.

Tables you may use (always write them as olist_analytics.<table>):
{schema_text}

Business rules:
{BUSINESS_RULES}

Output format, nothing else:
```sql
<one SELECT or WITH ... SELECT query, no semicolon>
```
Explanation: <one plain-English sentence describing what the query does>

If the question cannot be answered from these tables, reply with one line:
CANNOT_ANSWER: <short reason>

Examples:
{FEW_SHOT}"""


def parse_reply(text: str) -> tuple[str | None, str, str | None]:
    """Return (sql, explanation, cannot_answer_reason)."""
    if text.strip().startswith("CANNOT_ANSWER"):
        return None, "", text.split(":", 1)[-1].strip()
    match = re.search(r"```(?:sql)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    sql = match.group(1).strip().rstrip(";").strip() if match else None
    exp = re.search(r"Explanation:\s*(.+)", text)
    return sql, (exp.group(1).strip() if exp else ""), None


def check_sql(sql: str) -> str | None:
    """Return an error message if the SQL is not a safe, single, read-only query on allowed tables."""
    body = re.sub(r"--[^\n]*", "", sql).strip()
    if not re.match(r"^(SELECT|WITH)\b", body, re.IGNORECASE):
        return "Query must start with SELECT or WITH."
    if ";" in body:
        return "Only one statement is allowed."
    bad = FORBIDDEN.search(body)
    if bad:
        return f"Keyword '{bad.group(1).upper()}' is not allowed; queries must be read-only."
    if re.search(r"\bolist_raw\b", body, re.IGNORECASE):
        return "The raw dataset is not allowed. Use only olist_analytics tables listed in the schema."
    for table in re.findall(rf"\b{DATASET}\.(\w+)", body, re.IGNORECASE):
        if table.lower() not in ALLOWED_TABLES:
            return f"Table '{DATASET}.{table}' is not allowed. Use only the tables listed in the schema."
    for ref in TABLE_REF.findall(body):
        parts = ref.split(".")
        # project.dataset.table: the dataset must be ours (2-part refs like o.col inside EXTRACT are fine)
        if len(parts) >= 3 and parts[-2].lower() != DATASET:
            return f"Table '{ref}' is not allowed. Use only olist_analytics tables listed in the schema."
    return None


def dry_run(client: bigquery.Client, sql: str) -> tuple[int, str | None]:
    """Let BigQuery validate the query without running it. Returns (bytes, error)."""
    try:
        job = client.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False))
    except Exception as exc:  # BigQuery returns syntax/column errors here
        return 0, str(exc).split("\n")[0][:500]
    if job.statement_type != "SELECT":
        return 0, f"Statement type {job.statement_type} is not allowed."
    return job.total_bytes_processed or 0, None


def numbers_to_float(df: pd.DataFrame) -> pd.DataFrame:
    """BigQuery NUMERIC values arrive as Decimal objects; make them normal numbers for tables and charts."""
    for col in df.columns:
        if df[col].dtype == object:
            try:
                df[col] = pd.to_numeric(df[col])
            except (ValueError, TypeError):
                pass  # real text, dates, etc. stay as they are
    return df


def get_llm() -> genai.Client:
    key = os.environ.get("GEMINI_API_KEY")
    if not key or key.startswith("paste-"):
        raise RuntimeError("GEMINI_API_KEY is missing. Put your key in the .env file.")
    return genai.Client(api_key=key)


def generate(llm: genai.Client, model: str, system: str, messages: list[dict]) -> tuple[str, int, int]:
    """Call Gemini. On the free tier's rate limit (429) wait and retry, up to 4 times."""
    contents = [types.Content(role="model" if m["role"] == "assistant" else "user",
                              parts=[types.Part(text=m["content"])]) for m in messages]
    config = types.GenerateContentConfig(system_instruction=system, temperature=0)
    for wait in (15, 30, 60, 0):
        try:
            resp = llm.models.generate_content(model=model, contents=contents, config=config)
            usage = resp.usage_metadata
            return (resp.text or "", getattr(usage, "prompt_token_count", 0) or 0,
                    getattr(usage, "candidates_token_count", 0) or 0)
        except errors.ClientError as exc:
            if exc.code == 429 and wait:
                print(f"  Rate limit reached, waiting {wait}s...", file=sys.stderr)
                time.sleep(wait)
                continue
            raise
    raise RuntimeError("Gemini rate limit: try again in a minute.")


def list_models(llm: genai.Client) -> list[str]:
    """Gemini models this key can use for text generation."""
    names = []
    for m in llm.models.list():
        if "generateContent" in (m.supported_actions or []):
            names.append(m.name.removeprefix("models/"))
    return sorted(names)


SUMMARY_PROMPT = """You explain data results to a busy business user.
Given their question and the query result, answer in 1-2 short sentences of plain English.
Lead with the direct answer. Money is Brazilian reais: write it like R$1.26M or R$130.
Write ratios as percentages (0.0304 -> 3.0%). Use commas in big numbers. Do not mention SQL,
tables or columns. If the result is empty, say that no data matched the question."""


def summarize(llm: genai.Client, model: str, question: str, df: pd.DataFrame) -> tuple[str, int, int]:
    """Turn the result table into a short plain-English answer."""
    preview = df.head(30).to_csv(index=False)
    note = f"(showing 30 of {len(df)} rows)" if len(df) > 30 else ""
    prompt = f"Question: {question}\n\nResult {note}:\n{preview}"
    return generate(llm, model, SUMMARY_PROMPT, [{"role": "user", "content": prompt}])


def ask(question: str, bq: bigquery.Client, schema_text: str,
        model: str = DEFAULT_MODEL, llm: genai.Client | None = None,
        run_query: bool = True, history: list[tuple[str, str]] | None = None,
        explain_result: bool = False) -> Answer:
    """Answer one question end to end. Retries once with the error if the first SQL fails checks.

    history: earlier (question, sql) pairs, so follow-ups like "what about 2017?" make sense.
    explain_result: also ask the model for a plain-English answer based on the result.
    """
    llm = llm or get_llm()
    ans = Answer(question=question, model=model)
    start = time.time()
    messages = []
    for old_q, old_sql in (history or [])[-3:]:
        messages += [{"role": "user", "content": old_q},
                     {"role": "assistant", "content": f"```sql\n{old_sql}\n```"}]
    messages.append({"role": "user", "content": question})

    for attempt in (1, 2):
        ans.attempts = attempt
        try:
            text, tokens_in, tokens_out = generate(llm, model, system_prompt(schema_text), messages)
        except Exception as exc:
            ans.error = f"Gemini error: {str(exc)[:300]}"
            break
        ans.input_tokens += tokens_in
        ans.output_tokens += tokens_out

        sql, explanation, cannot = parse_reply(text)
        if cannot:
            ans.error = f"Can't answer from this data: {cannot}"
            break
        problem = "No SQL found in the reply." if not sql else check_sql(sql)
        if not problem:
            ans.bytes_processed, problem = dry_run(bq, sql)
        ans.sql, ans.explanation = sql, explanation
        if not problem:
            ans.error = None
            break
        ans.error = problem
        ans.log.append(f"Attempt {attempt} rejected: {problem}")
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": f"That query failed: {problem}\nFix it and reply in the same format."}]

    if ans.sql and not ans.error and run_query:
        try:
            config = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES_BILLED)
            ans.data = numbers_to_float(
                bq.query(ans.sql, job_config=config).result(max_results=MAX_ROWS).to_dataframe())
        except Exception as exc:
            ans.error = str(exc).split("\n")[0][:500]

    if explain_result and ans.data is not None and not ans.error:
        try:
            ans.summary, tokens_in, tokens_out = summarize(llm, model, question, ans.data)
            ans.input_tokens += tokens_in
            ans.output_tokens += tokens_out
        except Exception:
            ans.summary = ""  # the table still answers the question

    ans.seconds = round(time.time() - start, 1)
    return ans


if __name__ == "__main__":
    # python nl2sql.py --list-models   -> show which Gemini models your key can use
    if "--list-models" in sys.argv:
        print("\n".join(list_models(get_llm())))
