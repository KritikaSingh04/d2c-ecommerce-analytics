<img src="images/banner.svg" alt="D2C E-commerce Analytics Platform: raw orders to BigQuery, Airflow, Metabase and plain-English answers" width="100%">

### Pipeline to Insights

https://github.com/user-attachments/assets/d9c166be-2a92-4551-92ec-2386eb9cdb97

<p align="center">
<b>Python</b> · <b>SQL</b> · <b>BigQuery</b> · <b>Airflow</b> · <b>Metabase</b> · <b>Gemini API</b> · <b>Streamlit</b> · <b>Docker</b>
</p>

I built this to practise the work a BI team at a D2C brand does every week: get messy order data into a warehouse, model it into numbers people trust, put those numbers on a dashboard, and let someone without SQL ask their own questions.

It runs on the public [Olist dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), about 100,000 real orders from a Brazilian online marketplace, 2016–2018.

<img src="images/dashboard.png" alt="D2C Growth Dashboard in Metabase" width="100%">

## How it fits together

```mermaid
flowchart LR
    A["Olist CSVs<br/>9 tables"] -->|load_raw.py| B[("BigQuery<br/>olist_raw")]
    B -->|staging| C["stg_* tables"]
    C -->|core| D["fct_orders<br/>fct_order_items<br/>dim_customers"]
    D -->|marts| E["mart_* tables"]
    E --> F{"6 quality<br/>checks"}
    F -->|pass| G["Metabase<br/>dashboard"]
    D --> H["Ask the Data<br/>Gemini + Streamlit"]
    E --> H
    I["Airflow<br/>daily DAG"] -. runs .-> B
```

1. **Load.** `load_raw.py` uploads the 9 CSVs to BigQuery untouched, every column as text, so the raw layer always matches the source.
2. **Transform.** 11 SQL models clean the data (staging), model the business (one row per order, order line and real customer), and pre-aggregate what the dashboard needs (marts).
3. **Check.** Six data-quality checks run last. If any fails, the run stops and the dashboard keeps yesterday's good data.
4. **Schedule.** An Airflow DAG runs all of it daily, one step after another: `load_raw → build_staging → build_core → build_marts → quality_checks`.
5. **Use.** Metabase reads the marts. *Ask the Data* lets you type a question and get an answer.

<details>
<summary><b>A successful Airflow run</b></summary>
<br>
<img src="images/airflow_dag.png" alt="Airflow DAG with all five tasks successful" width="100%">
</details>

## What the data said

Jan 2017 to Aug 2018, money in Brazilian reais.

**Customers almost never came back.** Of 94,990 customers, only **3.04%** ever placed a second order. New-customer cohorts grew more than five-fold during 2017 (752 first-time buyers in January, 4,130 in August), but in every cohort fewer than 1 in 100 people bought again the following month. Growth came from acquisition, not loyalty.

**Health & beauty was the category to watch.** It was the largest by revenue (**R$1.26M**), and its monthly revenue rose about ten-fold, from roughly R$13k to R$120k, while the business overall levelled off at about R$1.0–1.15M a month through 2018.

**But beauty buyers didn't stay either.** Their repeat rate (2.8%) was about average. The most loyal of the big categories were home goods: furniture_decor at 4.6% and bed_bath_table at 4.5%.

**Delivery mostly worked:** 90.3% of orders arrived on time, 8.0% late and 1.7% never arrived. The busiest month was November 2017, almost certainly Black Friday.

*One caution: Olist is a marketplace with thousands of sellers, not a single D2C brand, so these numbers are Olist's. What carries over is the method: the same pipeline, definitions and cohort analysis would run on any brand's order data.*

## Ask the Data

<img src="images/ask_the_data.png" alt="Ask the Data answering a question about monthly GMV in 2018" width="100%">

A small chat app for people who don't write SQL. You ask something like *"How did monthly GMV change during 2018?"* and get a one-line answer, a chart, the table behind it and, if you want it, the query. Follow-ups keep their context, so *"what about 2017?"* works.

Under the hood, Gemini writes the SQL, but it never runs unchecked:

- The model only sees the cleaned tables, their real column names (read live from BigQuery) and a handful of business rules, such as *"count customers by `customer_unique_id`"* and *"leave out cancelled orders"*.
- Every query must be a single read-only `SELECT` on approved tables. Raw tables, other datasets and anything that writes are rejected.
- BigQuery dry-runs the query first. If it fails, the error goes back to the model for one more try.
- Queries are capped at 1 GB scanned and 1,000 rows.
- The plain-English answer is written only from the rows that came back, so every claim can be checked against the table.

<details>
<summary><b>How accurate is it?</b></summary>
<br>

`eval.py` asks 20 business questions that each have a hand-written correct query, runs both, and compares the results (same rows, numbers within 1%).

| Model | Result |
|---|---|
| `gemini-3.1-flash-lite` (default) | **20 / 20** correct, no retries needed |
| `gemini-3.5-flash` | 8 / 8 correct before the free tier's quota ran out |

Twenty fairly direct questions is a small test. It shows the grounding works; it doesn't prove the tool handles every messy real-world question. Harder, multi-step questions are what I'd add next.
</details>

## Decisions I made, and why

- **Raw data stays as text.** Converting types while loading hides problems; converting them in SQL makes every assumption visible and fixable.
- **Customers are counted by `customer_unique_id`, not `customer_id`.** Olist gives every order a new `customer_id`, so counting that makes every buyer look like a first-timer, and the repeat rate comes out as zero.
- **Cancelled and unavailable orders are excluded** from revenue and from "first purchase", so a cancelled order can't make someone look like a returning customer.
- **The dashboard reads small mart tables**, not the big fact tables, so it stays fast and every chart agrees on the same definitions.
- **The AI assistant gets rules and examples, not just a schema.** A schema can't say which orders count as revenue or how to count a customer, and those definitions are exactly where a model would otherwise guess.

## What broke along the way

- **"Access Denied" on the first load.** I had given the service account *BigLake Admin* instead of *BigQuery Admin*; the names are one letter apart. Reading the IAM page carefully fixed it.
- **Charts silently disappeared in the chat app.** BigQuery returns money as exact decimals, which the charting code didn't treat as numbers, so it skipped the chart without an error. Converting them on the way in fixed it.
- **Two Airflow runs at once.** Turning the DAG on started a scheduled run, and pressing Trigger started another. Both rebuilt the same tables. Setting `max_active_runs=1` means runs now queue instead of overlapping.
- **The free Gemini tier runs out.** The accuracy test hit the quota halfway through. The app now waits and retries on rate limits, and the test marks those questions as *skipped* instead of *wrong*, which would have quietly lowered the score.

## Run it yourself

<details>
<summary><b>Setup</b></summary>
<br>

You'll need Python 3.10+, Docker Desktop, a Google Cloud project with BigQuery (the free sandbox is enough), a service-account key with the *BigQuery Admin* role, a free Gemini API key from [Google AI Studio](https://aistudio.google.com/), and the [Olist CSVs](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce).

```bash
git clone https://github.com/KritikaSingh04/d2c-ecommerce-analytics.git
cd d2c-ecommerce-analytics
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # add your Gemini key and project ID
mkdir -p data/raw keys    # CSVs go in data/raw/, the key at keys/bq-key.json
```

| `.env` variable | Example | What it's for |
|---|---|---|
| `GEMINI_API_KEY` | `AIza...` | Gemini API calls |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Default model |
| `GCP_PROJECT` | `my-project-123` | BigQuery project ID |
| `GOOGLE_APPLICATION_CREDENTIALS` | `keys/bq-key.json` | BigQuery service-account key |

`.env`, `keys/` and `data/` are git-ignored.
</details>

<details>
<summary><b>Build the warehouse and open the app</b></summary>
<br>

```bash
python load_raw.py --project YOUR_PROJECT_ID
python run_transforms.py --project YOUR_PROJECT_ID              # all layers + checks
python run_transforms.py --project YOUR_PROJECT_ID --layer core # or staging, marts, checks

streamlit run app.py                                            # http://localhost:8501
python nl2sql.py --list-models                                  # models your key can use
python eval.py --models gemini-3.1-flash-lite --pause 4         # accuracy test
```
</details>

<details>
<summary><b>Airflow and Metabase (Docker)</b></summary>
<br>

```bash
docker run -d --name airflow -p 8080:8080 \
  -v "$PWD/dags:/opt/airflow/dags" -v "$PWD:/opt/airflow/project" \
  -e GOOGLE_APPLICATION_CREDENTIALS=/opt/airflow/project/keys/bq-key.json \
  -e GCP_PROJECT=YOUR_PROJECT_ID -e AIRFLOW__CORE__LOAD_EXAMPLES=False \
  -e _PIP_ADDITIONAL_REQUIREMENTS="google-cloud-bigquery pandas pyarrow" \
  apache/airflow:3.4.0 standalone
docker logs airflow 2>&1 | grep -i password      # login for http://localhost:8080

docker run -d --name metabase -p 3000:3000 -v metabase-data:/metabase-data \
  -e MB_DB_FILE=/metabase-data/metabase.db metabase/metabase
# http://localhost:3000, then add BigQuery with the same key, limited to olist_analytics
```
</details>

<details>
<summary><b>What's in the repo</b></summary>
<br>

```
load_raw.py              CSVs -> BigQuery, untouched
run_transforms.py        builds the SQL layers and runs the checks
sql/                     11 models: 01-05 staging, 06-08 core, 09-11 marts
dags/olist_pipeline.py   the daily Airflow DAG
nl2sql.py                Ask the Data: prompt, checks, dry run, retry
app.py                   the chat interface
eval.py                  20-question accuracy test
```
</details>

## If this were going to production

- Load only new and changed orders each day instead of reloading everything; the load is about 70% of each run.
- Move the SQL into dbt for lineage, docs and tests.
- Run Airflow on a managed service such as Cloud Composer, with alerts when a run fails.
- Give the assistant its own read-only account, so the query checks aren't the only safeguard.
- Use a paid tier or Vertex AI for private company data, so questions aren't used for model training.

---

<sub>Built by <b>Kritika Singh</b> · <a href="https://github.com/KritikaSingh04">GitHub</a> · kritika.singh2432@gmail.com · Data: <a href="https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce">Olist</a> (CC BY-NC-SA 4.0) · Code: MIT</sub>
