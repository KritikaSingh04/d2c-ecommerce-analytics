-- Fact table: one row per order with value, customer, delivery performance,
-- and which number order this is for the customer (1 = first purchase).
CREATE OR REPLACE TABLE olist_analytics.fct_orders AS
WITH items AS (
  SELECT
    order_id,
    COUNT(*)           AS item_count,
    SUM(price)         AS items_value,
    SUM(freight_value) AS freight_value
  FROM olist_analytics.stg_order_items
  GROUP BY order_id
),
payments AS (
  SELECT
    order_id,
    SUM(payment_value) AS payment_value,
    -- the main payment method is the part that paid the most
    ARRAY_AGG(payment_type ORDER BY payment_value DESC LIMIT 1)[OFFSET(0)] AS main_payment_type
  FROM olist_analytics.stg_payments
  GROUP BY order_id
),
orders AS (
  SELECT
    o.*,
    c.customer_unique_id,
    c.state AS customer_state,
    o.order_status NOT IN ('canceled', 'unavailable') AS is_valid_order
  FROM olist_analytics.stg_orders AS o
  JOIN olist_analytics.stg_customers AS c
    ON c.customer_id = o.customer_id
)
SELECT
  o.order_id,
  o.customer_unique_id,
  o.customer_state,
  o.order_status,
  o.is_valid_order,
  o.purchased_at,
  DATE(o.purchased_at)                                  AS order_date,
  DATE_TRUNC(DATE(o.purchased_at), MONTH)               AS order_month,
  COALESCE(i.item_count, 0)                             AS item_count,
  COALESCE(i.items_value, 0)                            AS items_value,
  COALESCE(i.freight_value, 0)                          AS freight_value,
  COALESCE(i.items_value, 0) + COALESCE(i.freight_value, 0) AS order_value,
  p.payment_value,
  p.main_payment_type,
  o.delivered_at IS NOT NULL                            AS is_delivered,
  DATE_DIFF(DATE(o.delivered_at), DATE(o.purchased_at), DAY) AS delivery_days,
  o.delivered_at > o.estimated_delivery_at              AS is_late,
  -- counts only valid orders, so a cancelled order is never a customer's "first order"
  IF(o.is_valid_order,
     ROW_NUMBER() OVER (PARTITION BY o.customer_unique_id, o.is_valid_order
                        ORDER BY o.purchased_at, o.order_id),
     NULL)                                              AS customer_order_number
FROM orders AS o
LEFT JOIN items AS i    ON i.order_id = o.order_id
LEFT JOIN payments AS p ON p.order_id = o.order_id;
