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
    FROM read_parquet('data/ods/stores/dt=*/stores.parquet', hive_partitioning = true)
)
SELECT
    store_id,
    store_name,
    is_active,
    ingested_at_utc
FROM ranked
WHERE rn = 1;

-- 2. 每日汇率维度表（行转列：按日期聚合 USD 对 CNY/EUR/GBP 汇率）
CREATE OR REPLACE TABLE dim_fx_daily AS
WITH dedup AS (
    SELECT
        CAST("date" AS DATE) AS rate_date,
        UPPER(TRIM(CAST(quote AS VARCHAR))) AS quote_currency,
        TRY_CAST(rate AS DECIMAL(12, 6)) AS rate,
        ROW_NUMBER() OVER (
            PARTITION BY CAST("date" AS DATE), UPPER(TRIM(CAST(quote AS VARCHAR)))
            ORDER BY CAST(ingested_at_utc AS TIMESTAMPTZ) DESC
        ) AS rn
    FROM read_parquet('data/ods/fx_rates/dt=*/fx_rates.parquet', hive_partitioning = true)
)
SELECT
    rate_date,
    MAX(CASE WHEN quote_currency = 'CNY' THEN rate END) AS usd_to_cny,
    MAX(CASE WHEN quote_currency = 'EUR' THEN rate END) AS usd_to_eur,
    MAX(CASE WHEN quote_currency = 'GBP' THEN rate END) AS usd_to_gbp
FROM dedup
WHERE rn = 1
GROUP BY rate_date;