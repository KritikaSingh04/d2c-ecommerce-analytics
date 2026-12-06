"""Daily ELT pipeline for the Olist e-commerce analytics project.

    load_raw -> build_staging -> build_core -> build_marts -> quality_checks

Each task runs one of the project's scripts. If a task fails, the tasks after
it do not run, so the dashboard never reads half-built or unchecked tables.
"""
import os
import subprocess
from datetime import datetime, timedelta

try:  # Airflow 3
    from airflow.sdk import dag, task
except ImportError:  # Airflow 2
    from airflow.decorators import dag, task

PROJECT_DIR = "/opt/airflow/project"
GCP_PROJECT = os.environ.get("GCP_PROJECT", "ecommerce-analytics-516813")


def run_script(script: str, *extra_args: str) -> None:
    """Run one project script and show its output in the Airflow task log."""
    cmd = ["python", f"{PROJECT_DIR}/{script}", "--project", GCP_PROJECT, *extra_args]
    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    print(result.stdout)
    if result.returncode != 0:
        print(result.stderr)
        raise RuntimeError(f"{script} failed with exit code {result.returncode}")


@dag(
    dag_id="olist_elt_pipeline",
    description="Load Olist CSVs into BigQuery, build analytics tables, run quality checks",
    schedule="@daily",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=2)},
    tags=["olist", "elt", "bigquery"],
)
def olist_elt_pipeline():

    @task
    def load_raw():
        """Extract + Load: CSV files -> olist_raw dataset."""
        run_script("load_raw.py")

    @task
    def build_staging():
        """Clean each raw table: types, translations."""
        run_script("run_transforms.py", "--layer", "staging")

    @task
    def build_core():
        """Fact and dimension tables: orders, order items, customers."""
        run_script("run_transforms.py", "--layer", "core")

    @task
    def build_marts():
        """Dashboard tables: monthly KPIs, cohorts, categories."""
        run_script("run_transforms.py", "--layer", "marts")

    @task
    def quality_checks():
        """Stop the pipeline if the data looks wrong."""
        run_script("run_transforms.py", "--layer", "checks")

    load_raw() >> build_staging() >> build_core() >> build_marts() >> quality_checks()


olist_elt_pipeline()
