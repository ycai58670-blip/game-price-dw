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
    FROM read_parquet('data/ods/fx_rates/**/*.parquet', union_by_name = true)
)
SELECT
    rate_date,
    MAX(CASE WHEN quote_currency = 'CNY' THEN rate END) AS usd_to_cny,
    MAX(CASE WHEN quote_currency = 'EUR' THEN rate END) AS usd_to_eur,
    MAX(CASE WHEN quote_currency = 'GBP' THEN rate END) AS usd_to_gbp
FROM dedup
WHERE rn = 1
GROUP BY rate_date;
