CREATE OR REPLACE TABLE dwd_run_manifest AS
SELECT
    CAST(snapshot_date AS DATE) AS snapshot_date,
    CAST(run_id AS VARCHAR) AS run_id,
    CAST(started_at_utc AS TIMESTAMPTZ) AS started_at_utc,
    CAST(finished_at_utc AS TIMESTAMPTZ) AS finished_at_utc,
    CAST(request_success AS BOOLEAN) AS request_success,
    CAST(manifest_status AS VARCHAR) AS manifest_status,
    CAST(pages_requested AS INTEGER) AS pages_requested,
    CAST(pages_fetched AS INTEGER) AS pages_fetched,
    CAST(total_pages_reported AS INTEGER) AS total_pages_reported,
    CAST(row_count AS INTEGER) AS row_count,
    CAST(stores_request_success AS BOOLEAN) AS stores_request_success,
    CAST(store_count AS INTEGER) AS store_count,
    CAST(deal_store_count AS INTEGER) AS deal_store_count,
    CAST(unknown_deal_store_count AS INTEGER) AS unknown_deal_store_count,
    CAST(total_pages_header_present AS BOOLEAN) AS total_pages_header_present,
    CAST(query_on_sale AS BOOLEAN) AS query_on_sale,
    CAST(query_sort_by AS VARCHAR) AS query_sort_by,
    CAST(error_type AS VARCHAR) AS error_type
FROM read_parquet('data/ods/run_manifests/**/*.parquet', union_by_name = true);
