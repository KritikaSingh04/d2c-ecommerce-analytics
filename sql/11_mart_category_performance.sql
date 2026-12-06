-- Mart: performance by product category, including how often customers
-- whose first purchase was in that category come back (repeat rate).
-- Filter category = 'health_beauty' for the beauty view.
CREATE OR REPLACE TABLE olist_analytics.mart_category_performance AS
WITH sales AS (
  SELECT
    category,
    COUNT(DISTINCT order_id)           AS orders,
    ROUND(SUM(price), 2)               AS revenue,
    COUNT(DISTINCT customer_unique_id) AS customers,
    ROUND(AVG(price), 2)               AS avg_item_price
  FROM olist_analytics.fct_order_items
  WHERE is_valid_order
  GROUP BY category
),
acquired AS (
  SELECT
    first_order_category AS category,
    COUNT(*)             AS customers_acquired,
    ROUND(AVG(IF(is_repeat_customer, 1, 0)), 4) AS repeat_customer_rate
  FROM olist_analytics.dim_customers
  GROUP BY first_order_category
)
SELECT
  s.category,
  s.orders,
  s.revenue,
  s.customers,
  s.avg_item_price,
  a.customers_acquired,
  a.repeat_customer_rate
FROM sales AS s
LEFT JOIN acquired AS a
  ON a.category = s.category;
