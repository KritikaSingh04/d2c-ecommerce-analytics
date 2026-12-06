-- Fact table: one row per product line, with its category and order context.
-- Used for category mix and category-level analysis.
CREATE OR REPLACE TABLE olist_analytics.fct_order_items AS
SELECT
  i.order_id,
  i.order_item_id,
  i.product_id,
  COALESCE(p.category, 'unknown') AS category,
  i.price,
  i.freight_value,
  o.customer_unique_id,
  o.order_date,
  o.order_month,
  o.is_valid_order,
  o.customer_order_number
FROM olist_analytics.stg_order_items AS i
JOIN olist_analytics.fct_orders AS o
  ON o.order_id = i.order_id
LEFT JOIN olist_analytics.stg_products AS p
  ON p.product_id = i.product_id;
