-- Staging: one row per order, with text columns converted to real timestamps.
CREATE OR REPLACE TABLE olist_analytics.stg_orders AS
SELECT
  order_id,
  customer_id,
  order_status,
  SAFE_CAST(order_purchase_timestamp AS TIMESTAMP)      AS purchased_at,
  SAFE_CAST(order_approved_at AS TIMESTAMP)             AS approved_at,
  SAFE_CAST(order_delivered_carrier_date AS TIMESTAMP)  AS shipped_at,
  SAFE_CAST(order_delivered_customer_date AS TIMESTAMP) AS delivered_at,
  SAFE_CAST(order_estimated_delivery_date AS TIMESTAMP) AS estimated_delivery_at
FROM olist_raw.orders;
