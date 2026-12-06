"""Measure how often the assistant gets the right answer.

Each test question has a hand-written "gold" query. The assistant's query and the
gold query are both run, and the results are compared (execution accuracy):
same number of rows, and every gold column's values appear in some column of
the assistant's result (numbers within 1%).

Usage:
    python eval.py                                   # default model
    python eval.py --models gemini-3.1-flash-lite gemini-3.5-flash
"""
import argparse
import math
import re
import time
from datetime import date, datetime

import pandas as pd

import nl2sql

A = "olist_analytics"
TESTS = [
    ("How many orders were placed, excluding cancelled and unavailable ones?",
     f"SELECT COUNT(*) FROM {A}.fct_orders WHERE is_valid_order"),
    ("What was the total GMV in 2017?",
     f"SELECT SUM(order_value) FROM {A}.fct_orders WHERE is_valid_order AND EXTRACT(YEAR FROM order_date) = 2017"),
    ("Which 5 product categories had the highest revenue?",
     f"SELECT category FROM {A}.mart_category_performance ORDER BY revenue DESC LIMIT 5"),
    ("What was the average order value each month from January to August 2018?",
     f"SELECT aov FROM {A}.mart_monthly_kpis WHERE order_month BETWEEN '2018-01-01' AND '2018-08-01'"),
    ("What percentage of customers made more than one purchase?",
     f"SELECT 100 * AVG(IF(is_repeat_customer, 1, 0)) FROM {A}.dim_customers"),
    ("Which state has the most customers?",
     f"SELECT customer_state FROM {A}.dim_customers GROUP BY customer_state ORDER BY COUNT(*) DESC LIMIT 1"),
    ("What percentage of delivered orders arrived late?",
     f"SELECT 100 * COUNTIF(is_late) / COUNTIF(is_delivered) FROM {A}.fct_orders WHERE is_valid_order"),
    ("What is the most common payment method?",
     f"SELECT main_payment_type FROM {A}.fct_orders WHERE is_valid_order "
     f"GROUP BY main_payment_type ORDER BY COUNT(*) DESC LIMIT 1"),
    ("How many orders included health_beauty products?",
     f"SELECT COUNT(DISTINCT order_id) FROM {A}.fct_order_items WHERE category = 'health_beauty' AND is_valid_order"),
    ("What was the month-1 retention rate, as a percentage, for customers who first bought in January 2017?",
     f"SELECT 100 * retention_rate FROM {A}.mart_cohort_retention "
     f"WHERE cohort_month = '2017-01-01' AND months_since_first_order = 1"),
    ("Among categories that acquired at least 1,000 customers, which has the highest repeat customer rate?",
     f"SELECT category FROM {A}.mart_category_performance WHERE customers_acquired >= 1000 "
     f"ORDER BY repeat_customer_rate DESC LIMIT 1"),
    ("What was GMV in November 2017?",
     f"SELECT gmv FROM {A}.mart_monthly_kpis WHERE order_month = '2017-11-01'"),
    ("Which month had the most orders?",
     f"SELECT order_month FROM {A}.mart_monthly_kpis ORDER BY orders DESC LIMIT 1"),
    ("What is the average delivery time in days for delivered orders?",
     f"SELECT AVG(delivery_days) FROM {A}.fct_orders WHERE is_valid_order AND is_delivered"),
    ("How many customers made their first purchase in 2018?",
     f"SELECT COUNT(*) FROM {A}.dim_customers WHERE EXTRACT(YEAR FROM first_order_date) = 2018"),
    ("What is the average lifetime value of repeat customers?",
     f"SELECT AVG(lifetime_value) FROM {A}.dim_customers WHERE is_repeat_customer"),
    ("Which 3 states generated the most GMV?",
     f"SELECT customer_state FROM {A}.fct_orders WHERE is_valid_order "
     f"GROUP BY customer_state ORDER BY SUM(order_value) DESC LIMIT 3"),
    ("What percentage of product revenue came from health_beauty?",
     f"SELECT 100 * SUM(IF(category = 'health_beauty', price, 0)) / SUM(price) "
     f"FROM {A}.fct_order_items WHERE is_valid_order"),
    ("How many orders contained more than one item?",
     f"SELECT COUNT(*) FROM {A}.fct_orders WHERE is_valid_order AND item_count > 1"),
    ("What is the average order value for orders paid mainly by boleto?",
     f"SELECT AVG(order_value) FROM {A}.fct_orders WHERE is_valid_order AND main_payment_type = 'boleto'"),
]


def normalise(value):
    """Make values comparable: numbers as floats, dates/months as 'YYYY-MM', text lowercased."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.strftime("%Y-%m")
    if isinstance(value, bool):
        return str(value).lower()
    try:
        return float(value)
    except (TypeError, ValueError):
        text = str(value).strip().lower()
        return text[:7] if re.match(r"^\d{4}-\d{2}", text) else text


def columns_match(gold: pd.Series, pred: pd.Series) -> bool:
    g = sorted((normalise(v) for v in gold), key=lambda v: (v is None, str(type(v)), v if v is not None else 0))
    p = sorted((normalise(v) for v in pred), key=lambda v: (v is None, str(type(v)), v if v is not None else 0))
    if len(g) != len(p):
        return False
    for a, b in zip(g, p):
        if isinstance(a, float) and isinstance(b, float):
            if not math.isclose(a, b, rel_tol=0.01, abs_tol=0.01):
                return False
        elif a != b:
            return False
    return True


def results_match(gold: pd.DataFrame, pred: pd.DataFrame) -> bool:
    if pred is None or len(gold) != len(pred):
        return False
    return all(any(columns_match(gold[g], pred[p]) for p in pred.columns) for g in gold.columns)


def run_eval(models: list[str], pause: float = 4.0) -> pd.DataFrame:
    llm = nl2sql.get_llm()
    bq = nl2sql.get_bq_client()
    schema_text = nl2sql.build_schema_text(bq)
    gold_results = [bq.query(sql).result().to_dataframe() for _, sql in TESTS]

    rows = []
    for model in models:
        print(f"\n=== {model} ===")
        for (question, _), gold in zip(TESTS, gold_results):
            ans = nl2sql.ask(question, bq, schema_text, model=model, llm=llm)
            time.sleep(pause)  # stay under the free tier's requests-per-minute limit
            correct = ans.error is None and results_match(gold, ans.data)
            print(f"  {'PASS' if correct else 'FAIL'}  {question}")
            if not correct:
                print(f"        {ans.error or 'Result differs from gold answer.'}")
            rows.append({"model": model, "question": question, "correct": correct,
                         "attempts": ans.attempts, "seconds": ans.seconds,
                         "input_tokens": ans.input_tokens, "output_tokens": ans.output_tokens,
                         "sql": ans.sql, "error": ans.error})
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=[nl2sql.DEFAULT_MODEL])
    parser.add_argument("--pause", type=float, default=4.0, help="seconds between questions (free-tier limit)")
    args = parser.parse_args()

    results = run_eval(args.models, args.pause)
    results.to_csv("eval_results.csv", index=False)

    summary = results.groupby("model").agg(
        correct=("correct", "sum"), questions=("correct", "size"),
        avg_seconds=("seconds", "mean"), avg_input_tokens=("input_tokens", "mean"),
        self_corrections=("attempts", lambda a: int((a > 1).sum())),
    )
    summary["accuracy"] = (100 * summary["correct"] / summary["questions"]).round(1).astype(str) + "%"
    print("\n" + summary.to_string())
    print("\nFull results saved to eval_results.csv")


if __name__ == "__main__":
    main()
