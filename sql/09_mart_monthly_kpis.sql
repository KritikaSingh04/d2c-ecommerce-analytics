-- Mart: the monthly numbers a D2C growth team reviews.
-- Months before Jan 2017 and after Aug 2018 have very few orders in this
-- dataset (the data is incomplete there), so they are left out.
CREATE OR REPLACE TABLE olist_analytics.mart_monthly_kpis AS
SELECT
  order_month,
  COUNT(*)                                      AS orders,
  COUNT(DISTINCT customer_unique_id)            AS customers,
  ROUND(SUM(order_value), 2)                    AS gmv,
  ROUND(AVG(order_value), 2)                    AS aov,
  COUNTIF(customer_order_number = 1)            AS first_orders,
  COUNTIF(customer_order_number > 1)            AS repeat_orders,
  ROUND(SAFE_DIVIDE(COUNTIF(customer_order_number > 1), COUNT(*)), 4) AS repeat_order_share,
  ROUND(AVG(delivery_days), 1)                  AS avg_delivery_days,
  ROUND(SAFE_DIVIDE(COUNTIF(is_late), COUNTIF(is_delivered)), 4)      AS late_delivery_rate
FROM olist_analytics.fct_orders
WHERE is_valid_order
  AND order_month BETWEEN DATE '2017-01-01' AND DATE '2018-08-01'
GROUP BY order_month;
