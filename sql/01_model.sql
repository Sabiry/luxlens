-- =====================================================================
-- 01_model.sql: turns the raw Shopify tables into one clean row per item.
--
-- Definitions (one place, used by every module):
--   item         = one Shopify product. Thrift stock is one-of-a-kind, so a
--                  product is a single physical piece, not a reorderable SKU.
--   in catalogue = published, active or sold, and not a sample/test product
--   listed_at    = first published date (falls back to created date)
--   sold         = appears in an order that was not cancelled
--   days_listed  = listed -> sold for sold items; listed -> today for unsold
--                  items (unsold items are "still waiting", not failures:
--                  the sell-through module treats them as censored)
--   margin       = sale or list price - unit cost (cost from Shopify's
--                  "Cost per item" field, when it has been filled in)
-- =====================================================================

DROP TABLE IF EXISTS sales;
CREATE TABLE sales AS
SELECT l.product_id,
       MIN(o.created_at)            AS sold_at,
       MIN(o.order_name)            AS order_name,
       MAX(l.unit_price)            AS sold_price,
       MAX(o.gateway)               AS gateway
FROM order_lines l
JOIN orders o ON o.order_id = l.order_id
WHERE COALESCE(o.cancelled_at, '') = ''
  AND l.product_id IS NOT NULL AND l.product_id <> ''
GROUP BY l.product_id;


DROP TABLE IF EXISTS items;
CREATE TABLE items AS
WITH base AS (
    SELECT p.*,
           COALESCE(NULLIF(p.published_at, ''), p.created_at)          AS listed_at,
           LOWER(TRIM(p.product_type))                                 AS type_key,
           '|' || LOWER(COALESCE(p.tags, '')) || '|'                   AS tag_str,
           '|' || COALESCE(p.collections, '') || '|'                   AS coll_str
    FROM products p
)
SELECT b.product_id,
       b.handle,
       b.title,
       b.status,
       b.product_type,
       COALESCE(m.category, 'Unmapped')                                AS category,
       CASE WHEN b.tag_str LIKE '%|women|%' OR b.coll_str LIKE '%|Women|%' THEN
                CASE WHEN b.tag_str LIKE '%|men|%' THEN 'Unisex' ELSE 'Women' END
            WHEN b.tag_str LIKE '%|men|%' OR b.coll_str LIKE '%|Men|%' THEN 'Men'
            ELSE 'Unknown' END                                         AS gender,
       COALESCE(NULLIF(b.brand, ''), NULLIF(b.vendor, ''), 'Unknown')  AS brand,
       CASE WHEN b.condition <> '' THEN b.condition
            WHEN b.tag_str LIKE '%|condition-premium-plus|%' THEN 'Premium+'
            WHEN b.tag_str LIKE '%|condition-premium|%' THEN 'Premium'
            ELSE 'Missing' END                                         AS condition,
       COALESCE(NULLIF(b.tagged_size, ''),
                CASE WHEN b.size_eu <> '' THEN 'EU ' || b.size_eu END,
                NULLIF(REPLACE(b.variant_option, 'Default Title', ''), ''),
                'Missing')                                             AS size,
       CAST(b.price AS REAL)                                           AS price,
       CAST(NULLIF(b.unit_cost, '') AS REAL)                           AS unit_cost,
       CAST(b.image_count AS INTEGER)                                  AS image_count,
       b.chest, b.length, b.sleeve, b.waist, b.size_eu,
       b.seo_title, b.seo_description, b.collections,
       b.listed_at,
       s.sold_at,
       s.order_name,
       s.sold_price,
       CASE WHEN s.product_id IS NOT NULL THEN 1 ELSE 0 END            AS is_sold,
       ROUND(julianday(COALESCE(s.sold_at, (SELECT run_at FROM run_info)))
             - julianday(b.listed_at), 1)                              AS days_listed,
       pb.band                                                         AS price_band,
       CASE WHEN b.tag_str LIKE '%|sample|%' OR LOWER(b.title) LIKE '%(sample)%'
            THEN 1 ELSE 0 END                                          AS is_sample
FROM base b
LEFT JOIN category_map m ON m.type_key = b.type_key
LEFT JOIN sales s        ON s.product_id = b.product_id
LEFT JOIN price_bands pb ON CAST(b.price AS REAL) >= pb.low AND CAST(b.price AS REAL) < pb.high
WHERE (COALESCE(b.published_at, '') <> '' OR s.product_id IS NOT NULL OR b.status = 'ACTIVE')
  AND NOT (b.tag_str LIKE '%|sample|%' OR LOWER(b.title) LIKE '%(sample)%');


-- Items still for sale (in stock, active, not sold)
DROP VIEW IF EXISTS live_stock;
CREATE VIEW live_stock AS
SELECT i.*
FROM items i JOIN products p ON p.product_id = i.product_id
WHERE i.is_sold = 0 AND i.status = 'ACTIVE' AND CAST(COALESCE(NULLIF(p.total_inventory, ''), '1') AS INTEGER) > 0;
