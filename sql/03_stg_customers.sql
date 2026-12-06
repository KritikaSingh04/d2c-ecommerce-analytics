-- Staging: customers.
-- customer_id changes on every order; customer_unique_id is the real person.
-- Anything about repeat purchases must use customer_unique_id.
CREATE OR REPLACE TABLE olist_analytics.stg_customers AS
SELECT
  customer_id,
  customer_unique_id,
  customer_zip_code_prefix AS zip_code_prefix,
  customer_city            AS city,
  customer_state           AS state
FROM olist_raw.customers;
