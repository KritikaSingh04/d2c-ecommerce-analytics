"""Load the raw Olist CSVs into BigQuery (the "Extract + Load" part of ELT).

Every column is loaded as STRING on purpose: the raw layer keeps the data
exactly as it arrived, and type casting happens later in SQL inside BigQuery.

Usage:
    python load_raw.py --project YOUR_PROJECT_ID
"""
import argparse
from pathlib import Path

import pandas as pd
from google.cloud import bigquery

RAW_DIR = Path(__file__).parent / "data" / "raw"
DATASET = "olist_raw"
LOCATION = "US"


def table_name(csv_path: Path) -> str:
    """olist_orders_dataset.csv -> orders"""
    return csv_path.stem.removeprefix("olist_").removesuffix("_dataset")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, help="Your Google Cloud project ID")
    args = parser.parse_args()

    client = bigquery.Client(project=args.project)

    dataset = bigquery.Dataset(f"{args.project}.{DATASET}")
    dataset.location = LOCATION
    client.create_dataset(dataset, exists_ok=True)

    csv_files = sorted(RAW_DIR.glob("*.csv"))
    if not csv_files:
        raise SystemExit(f"No CSV files found in {RAW_DIR}. Unzip the Olist download there first.")

    loaded_at = pd.Timestamp.now(tz="UTC")

    for path in csv_files:
        # utf-8-sig strips the hidden byte-order mark some of these files start with
        df = pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
        df = df.replace({"": None})
        df["_loaded_at"] = loaded_at

        schema = [bigquery.SchemaField(col, "STRING") for col in df.columns if col != "_loaded_at"]
        schema.append(bigquery.SchemaField("_loaded_at", "TIMESTAMP"))

        job_config = bigquery.LoadJobConfig(schema=schema, write_disposition="WRITE_TRUNCATE")
        table_id = f"{args.project}.{DATASET}.{table_name(path)}"

        client.load_table_from_dataframe(df, table_id, job_config=job_config).result()
        print(f"Loaded {len(df):>9,} rows -> {table_id}")

    print("\nDone. Open BigQuery and check the olist_raw dataset.")


if __name__ == "__main__":
    main()
