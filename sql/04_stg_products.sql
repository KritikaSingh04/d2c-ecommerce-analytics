-- Staging: products, with Portuguese category names translated to English.
-- A few categories have no translation, so we fall back to the original name.
CREATE OR REPLACE TABLE olist_analytics.stg_products AS
SELECT
  p.product_id,
  COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category,
  SAFE_CAST(p.product_photos_qty AS INT64) AS photos_qty,
  SAFE_CAST(p.product_weight_g AS INT64)   AS weight_g
FROM olist_raw.products AS p
LEFT JOIN olist_raw.product_category_name_translation AS t
  ON t.product_category_name = p.product_category_name;
