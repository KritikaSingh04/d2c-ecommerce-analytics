-- Dimension: one row per real customer (customer_unique_id), valid orders only.
-- cohort_month = the month of their first purchase, used for retention.
CREATE OR REPLACE TABLE olist_analytics.dim_customers AS
WITH first_category AS (
  -- the category of the most expensive item in the customer's first order
  SELECT
    customer_unique_id,
    ARRAY_AGG(category ORDER BY price DESC LIMIT 1)[OFFSET(0)] AS first_order_category
  FROM olist_analytics.fct_order_items
  WHERE customer_order_number = 1
  GROUP BY customer_unique_id
)
SELECT
  o.customer_unique_id,
  ARRAY_AGG(o.customer_state ORDER BY o.purchased_at LIMIT 1)[OFFSET(0)] AS customer_state,
  MIN(o.order_date)                    AS first_order_date,
  DATE_TRUNC(MIN(o.order_date), MONTH) AS cohort_month,
  MAX(o.order_date)                    AS last_order_date,
  COUNT(*)                             AS total_orders,
  SUM(o.order_value)                   AS lifetime_value,
  COUNT(*) > 1                         AS is_repeat_customer,
  ANY_VALUE(f.first_order_category)    AS first_order_category
FROM olist_analytics.fct_orders AS o
LEFT JOIN first_category AS f
  ON f.customer_unique_id = o.customer_unique_id
WHERE o.is_valid_order
GROUP BY o.customer_unique_id;
