CREATE OR REPLACE TABLE dwd_deal_verification AS
SELECT
    CAST(snapshot_date AS DATE) AS snapshot_date,
    CAST(run_id AS VARCHAR) AS run_id,
    CAST(checked_at_utc AS TIMESTAMPTZ) AS checked_at_utc,
    CAST(task_id AS VARCHAR) AS task_id,
    CAST(missing_event_id AS VARCHAR) AS missing_event_id,
    CAST(deal_id AS VARCHAR) AS deal_id,
    CAST(store_id AS VARCHAR) AS store_id,
    CAST(game_id AS VARCHAR) AS game_id,
    CAST(last_listed_at AS DATE) AS last_listed_at,
    CAST(first_missing_at AS DATE) AS first_missing_at,
    CAST(source_snapshot_run_id AS VARCHAR) AS source_snapshot_run_id,
    CAST(request_status AS VARCHAR) AS request_status,
    CAST(promotion_status AS VARCHAR) AS promotion_status,
    TRY_CAST(sale_price_usd AS DECIMAL(10, 2)) AS sale_price_usd,
    TRY_CAST(normal_price_usd AS DECIMAL(10, 2)) AS normal_price_usd,
    CAST(evidence_source AS VARCHAR) AS evidence_source
FROM read_parquet('data/ods/verifications/**/*.parquet', union_by_name = true);
