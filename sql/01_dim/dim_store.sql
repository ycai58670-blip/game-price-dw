-- 1. 商店维度表（按最新抓取时间去重）
CREATE OR REPLACE TABLE dim_store AS
WITH ranked AS (
    SELECT
        CAST(storeID AS VARCHAR) AS store_id,
        TRIM(CAST(storeName AS VARCHAR)) AS store_name,
        COALESCE(TRY_CAST(isActive AS INTEGER), 0) = 1 AS is_active,
        CAST(ingested_at_utc AS TIMESTAMPTZ) AS ingested_at_utc,
        ROW_NUMBER() OVER (
            PARTITION BY CAST(storeID AS VARCHAR)
            ORDER BY CAST(ingested_at_utc AS TIMESTAMPTZ) DESC
        ) AS rn
    FROM read_parquet('data/ods/stores/**/*.parquet', union_by_name = true)
)
SELECT
    store_id,
    store_name,
    is_active,
    ingested_at_utc
FROM ranked
WHERE rn = 1;
