CREATE OR REPLACE TABLE ads_data_quality_metrics AS
WITH valid_runs AS (
    SELECT snapshot_date, run_id
    FROM dwd_run_manifest
    WHERE request_success AND manifest_status = 'VALID'
      AND query_on_sale AND query_sort_by = 'DealRating'
      AND pages_fetched >= total_pages_reported + 1
      AND total_pages_header_present
      AND row_count > 0
      AND stores_request_success
      AND unknown_deal_store_count = 0
),
ranked_runs AS (
    SELECT *, ROW_NUMBER() OVER (ORDER BY snapshot_date DESC, run_id DESC) AS rn
    FROM valid_runs
),
previous_objects AS (
    SELECT DISTINCT d.store_id, d.game_id
    FROM dwd_deal_daily_snapshot d
    JOIN ranked_runs r USING (snapshot_date, run_id)
    WHERE r.rn = 2
),
current_objects AS (
    SELECT DISTINCT d.store_id, d.game_id
    FROM dwd_deal_daily_snapshot d
    JOIN ranked_runs r USING (snapshot_date, run_id)
    WHERE r.rn = 1
),
pair_counts AS (
    SELECT
        COUNT(*) AS previous_count,
        COUNT(*) FILTER (WHERE c.game_id IS NOT NULL) AS retained_count,
        COUNT(*) FILTER (WHERE c.game_id IS NULL) AS lost_count
    FROM previous_objects p
    LEFT JOIN current_objects c USING (store_id, game_id)
),
event_counts AS (
    SELECT
        COUNT(DISTINCT missing_event_id) AS total_missing_events,
        COUNT(DISTINCT missing_event_id) FILTER (WHERE verification_attempt_count > 0) AS covered_missing_events,
        COUNT(DISTINCT missing_event_id) FILTER (WHERE lifecycle_status = 'ACTIVE_OFF_CHART') AS active_off_chart_events,
        COUNT(DISTINCT missing_event_id) FILTER (WHERE lifecycle_status IN ('ACTIVE_OFF_CHART', 'NO_ACTIVE_DEAL', 'ENDED')) AS classifiable_missing_events
    FROM ads_deal_lifecycle
    WHERE missing_event_id IS NOT NULL
),
verification_requests AS (
    SELECT
        COUNT(*) AS api_request_count,
        COUNT(*) FILTER (WHERE request_status = 'SUCCESS') AS successful_api_request_count,
        COUNT(*) FILTER (WHERE request_status <> 'SUCCESS') AS failed_api_request_count
    FROM dwd_deal_verification
),
latest AS (
    SELECT snapshot_date FROM ranked_runs WHERE rn = 1
)
SELECT
    (SELECT snapshot_date FROM latest) AS snapshot_date,
    p.previous_count,
    p.retained_count,
    p.lost_count,
    ROUND(100.0 * p.retained_count / NULLIF(p.previous_count, 0), 2) AS chart_retention_rate_pct,
    ROUND(100.0 * p.lost_count / NULLIF(p.previous_count, 0), 2) AS chart_churn_rate_pct,
    r.api_request_count,
    r.successful_api_request_count,
    r.failed_api_request_count,
    ROUND(100.0 * r.successful_api_request_count / NULLIF(r.api_request_count, 0), 2) AS verification_valid_response_rate_pct,
    e.total_missing_events,
    e.covered_missing_events,
    ROUND(100.0 * e.covered_missing_events / NULLIF(e.total_missing_events, 0), 2) AS missing_event_verification_coverage_pct,
    e.active_off_chart_events,
    e.classifiable_missing_events,
    ROUND(100.0 * e.active_off_chart_events / NULLIF(e.classifiable_missing_events, 0), 2) AS verified_still_on_sale_share_pct,
    ROUND(100.0 * e.active_off_chart_events / NULLIF(e.total_missing_events, 0), 2) AS all_missing_events_still_on_sale_lower_bound_pct
FROM pair_counts p
CROSS JOIN event_counts e
CROSS JOIN verification_requests r;
