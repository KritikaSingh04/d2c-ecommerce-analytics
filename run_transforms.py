"""Build the clean analytics tables in BigQuery (the "Transform" part of ELT).

Runs the .sql files in the sql/ folder in order (01_, 02_, ...), then runs
data-quality checks. If any check fails, the script stops with an error so
bad data never reaches the dashboard.

The --layer option lets Airflow run each stage as its own task:
    staging -> stg_*  tables (cleaned copies of the raw tables)
    core    -> fct_* and dim_* tables (business model)
    marts   -> mart_* tables (ready-made tables for the dashboard)
    checks  -> data-quality checks only
    all     -> everything above, in order (default)

Usage:
    python run_transforms.py --project YOUR_PROJECT_ID
    python run_transforms.py --project YOUR_PROJECT_ID --layer staging
"""
import argparse
from pathlib import Path

from google.cloud import bigquery

SQL_DIR = Path(__file__).parent / "sql"
ANALYTICS_DATASET = "olist_analytics"
LOCATION = "US"

LAYER_PREFIXES = {
    "staging": ("stg_",),
    "core": ("fct_", "dim_"),
    "marts": ("mart_",),
}

# Each check returns the number of bad rows. Anything above 0 fails the run.
CHECKS = {
    "fct_orders has at least one row":
        "SELECT IF(COUNT(*) = 0, 1, 0) FROM olist_analytics.fct_orders",
    "order_id is unique in fct_orders":
        "SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM olist_analytics.fct_orders",
    "every order has a purchase time":
        "SELECT COUNTIF(purchased_at IS NULL) FROM olist_analytics.fct_orders",
    "every order matched a customer":
        "SELECT (SELECT COUNT(*) FROM olist_analytics.stg_orders)"
        " - (SELECT COUNT(*) FROM olist_analytics.fct_orders)",
    "no negative prices":
        "SELECT COUNTIF(price < 0 OR freight_value < 0) FROM olist_analytics.stg_order_items",
    "customer_unique_id is unique in dim_customers":
        "SELECT COUNT(*) - COUNT(DISTINCT customer_unique_id) FROM olist_analytics.dim_customers",
}


def table_name(sql_path: Path) -> str:
    """06_fct_orders.sql -> fct_orders"""
    return sql_path.stem.split("_", 1)[1]


def sql_files_for(layer: str) -> list[Path]:
    files = sorted(SQL_DIR.glob("*.sql"))
    if layer == "all":
        return files
    return [f for f in files if table_name(f).startswith(LAYER_PREFIXES[layer])]


def build_tables(client: bigquery.Client, project: str, files: list[Path]) -> None:
    print("Building tables:")
    for path in files:
        client.query(path.read_text()).result()
        table = table_name(path)
        rows = client.get_table(f"{project}.{ANALYTICS_DATASET}.{table}").num_rows
        print(f"  {table:<28} {rows:>9,} rows")


def run_checks(client: bigquery.Client) -> None:
    print("Data-quality checks:")
    failed = []
    for name, query in CHECKS.items():
        bad_rows = list(client.query(query).result())[0][0]
        status = "PASS" if bad_rows == 0 else f"FAIL ({bad_rows:,} bad rows)"
        print(f"  {status:<22} {name}")
        if bad_rows != 0:
            failed.append(name)
    if failed:
        raise SystemExit(f"{len(failed)} check(s) failed. Fix the data before using the dashboard.")
    print("All checks passed.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, help="Your Google Cloud project ID")
    parser.add_argument("--layer", default="all", choices=["all", "staging", "core", "marts", "checks"])
    args = parser.parse_args()

    client = bigquery.Client(project=args.project)

    dataset = bigquery.Dataset(f"{args.project}.{ANALYTICS_DATASET}")
    dataset.location = LOCATION
    client.create_dataset(dataset, exists_ok=True)

    if args.layer != "checks":
        files = sql_files_for(args.layer)
        if not files:
            raise SystemExit(f"No .sql files found for layer '{args.layer}' in {SQL_DIR}")
        build_tables(client, args.project, files)

    if args.layer in ("checks", "all"):
        if args.layer == "all":
            print()
        run_checks(client)

    print(f"\nDone: layer '{args.layer}'.")


if __name__ == "__main__":
    main()
