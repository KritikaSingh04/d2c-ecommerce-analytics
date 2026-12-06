-- Mart: cohort retention. For customers who first bought in a given month,
-- what share bought again 1, 2, 3... months later?
CREATE OR REPLACE TABLE olist_analytics.mart_cohort_retention AS
WITH activity AS (
  SELECT DISTINCT
    o.customer_unique_id,
    c.cohort_month,
    DATE_DIFF(o.order_month, c.cohort_month, MONTH) AS months_since_first_order
  FROM olist_analytics.fct_orders AS o
  JOIN olist_analytics.dim_customers AS c
    ON c.customer_unique_id = o.customer_unique_id
  WHERE o.is_valid_order
),
cohort_size AS (
  SELECT cohort_month, COUNT(*) AS cohort_customers
  FROM olist_analytics.dim_customers
  GROUP BY cohort_month
)
SELECT
  a.cohort_month,
  a.months_since_first_order,
  s.cohort_customers,
  COUNT(*)                                   AS active_customers,
  ROUND(COUNT(*) / s.cohort_customers, 4)    AS retention_rate
FROM activity AS a
JOIN cohort_size AS s
  ON s.cohort_month = a.cohort_month
GROUP BY a.cohort_month, a.months_since_first_order, s.cohort_customers;
