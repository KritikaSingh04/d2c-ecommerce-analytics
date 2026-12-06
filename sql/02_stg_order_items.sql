-- Staging: one row per product line inside an order, with prices as numbers.
CREATE OR REPLACE TABLE olist_analytics.stg_order_items AS
SELECT
  order_id,
  SAFE_CAST(order_item_id AS INT64)          AS order_item_id,
  product_id,
  seller_id,
  SAFE_CAST(shipping_limit_date AS TIMESTAMP) AS shipping_limit_at,
  SAFE_CAST(price AS NUMERIC)                 AS price,
  SAFE_CAST(freight_value AS NUMERIC)         AS freight_value
FROM olist_raw.order_items;
