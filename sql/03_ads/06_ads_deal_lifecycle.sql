CREATE OR REPLACE TABLE ads_deal_lifecycle AS
WITH valid_runs AS (
    SELECT
        snapshot_date,
        run_id,
        started_at_utc,
        ROW_NUMBER() OVER (ORDER BY started_at_utc, run_id) AS run_seq
    FROM dwd_run_manifest
    WHERE request_success
      AND manifest_status = 'VALID'
      AND query_on_sale
      AND query_sort_by = 'DealRating'
      AND pages_fetched >= total_pages_reported + 1
      AND total_pages_header_present
      AND row_count > 0
      AND stores_request_success
      AND unknown_deal_store_count = 0
),
observations AS (
    SELECT d.*, r.run_seq, r.started_at_utc
    FROM dwd_deal_daily_snapshot d
    JOIN valid_runs r USING (snapshot_date, run_id)
),
object_summary AS (
    SELECT
        store_id,
        game_id,
        MIN(snapshot_date) AS first_seen_at,
        MIN(run_seq) AS first_seen_run_seq,
        MAX(snapshot_date) AS last_listed_at,
        MAX(run_seq) AS last_listed_run_seq,
        arg_min(run_id, run_seq) AS first_seen_run_id,
        arg_max(run_id, run_seq) AS last_listed_run_id,
        arg_max(deal_id, run_seq) AS deal_id,
        arg_max(game_title, run_seq) AS game_title,
        arg_max(sale_price_usd, run_seq) AS last_sale_price_usd,
        arg_max(normal_price_usd, run_seq) AS last_normal_price_usd,
        arg_max(discount_pct, run_seq) AS last_discount_pct
    FROM observations
    GROUP BY store_id, game_id
),
latest_run AS (
    SELECT snapshot_date, run_id, run_seq
    FROM valid_runs ORDER BY run_seq DESC LIMIT 1
),
missing_events AS (
    SELECT
        o.*,
        r.snapshot_date AS first_missing_at,
        r.run_id AS first_missing_run_id
    FROM object_summary o
    JOIN valid_runs r ON r.run_seq = o.last_listed_run_seq + 1
    WHERE o.last_listed_run_seq < (SELECT run_seq FROM latest_run)
),
event_keys AS (
    SELECT
        *,
        md5(CONCAT(store_id, ':', game_id, ':', first_seen_run_id)) AS observed_episode_id,
        md5(CONCAT(store_id, ':', game_id, ':', last_listed_run_id, ':', first_missing_run_id)) AS missing_event_id
    FROM missing_events
),
verification_summary AS (
    SELECT
        missing_event_id,
        COUNT(*) AS attempt_count,
        MAX(checked_at_utc) AS last_checked_at,
        arg_max(promotion_status, checked_at_utc) FILTER (WHERE promotion_status IN ('ACTIVE', 'NO_ACTIVE_DEAL')) AS classified_status,
        arg_max(evidence_source, checked_at_utc) FILTER (WHERE promotion_status IN ('ACTIVE', 'NO_ACTIVE_DEAL')) AS evidence_source,
        MAX(checked_at_utc) FILTER (WHERE promotion_status IN ('ACTIVE', 'NO_ACTIVE_DEAL')) AS classified_at
    FROM dwd_deal_verification
    GROUP BY missing_event_id
),
current_objects AS (
    SELECT store_id, game_id FROM object_summary
    WHERE last_listed_run_seq = (SELECT run_seq FROM latest_run)
)
SELECT
    e.store_id,
    e.game_id,
    e.deal_id,
    e.observed_episode_id,
    e.missing_event_id,
    e.game_title,
    e.first_seen_at,
    e.first_seen_at = (SELECT MIN(snapshot_date) FROM valid_runs) AS first_seen_left_censored,
    e.last_listed_at,
    CASE WHEN v.classified_status = 'ACTIVE' THEN CAST(v.classified_at AS DATE) ELSE e.last_listed_at END AS last_active_at,
    e.first_missing_at,
    CASE WHEN v.classified_status = 'NO_ACTIVE_DEAL' THEN CAST(v.classified_at AS DATE) END AS confirmed_end_at,
    e.last_sale_price_usd,
    e.last_normal_price_usd,
    e.last_discount_pct,
    COALESCE(v.attempt_count, 0) AS verification_attempt_count,
    v.last_checked_at,
    CASE
        WHEN c.game_id IS NOT NULL THEN 'ACTIVE'
        WHEN v.classified_status = 'ACTIVE' THEN 'ACTIVE_OFF_CHART'
        WHEN v.classified_status = 'NO_ACTIVE_DEAL' THEN 'NO_ACTIVE_DEAL'
        WHEN COALESCE(v.attempt_count, 0) >= 3 THEN 'UNRESOLVED'
        ELSE 'UNOBSERVED'
    END AS lifecycle_status,
    COALESCE(v.evidence_source, CASE WHEN c.game_id IS NOT NULL THEN 'MAIN_CHART' ELSE 'MISSING_FROM_VALID_SNAPSHOT' END) AS evidence_source,
    CASE WHEN c.game_id IS NULL AND COALESCE(v.attempt_count, 0) < 3 AND v.classified_status IS NULL THEN TRUE ELSE FALSE END AS needs_verification
FROM event_keys e
LEFT JOIN verification_summary v USING (missing_event_id)
LEFT JOIN current_objects c USING (store_id, game_id)

UNION ALL

SELECT
    o.store_id,
    o.game_id,
    o.deal_id,
    md5(CONCAT(o.store_id, ':', o.game_id, ':', o.first_seen_run_id)) AS observed_episode_id,
    NULL AS missing_event_id,
    o.game_title,
    o.first_seen_at,
    o.first_seen_at = (SELECT MIN(snapshot_date) FROM valid_runs) AS first_seen_left_censored,
    o.last_listed_at,
    o.last_listed_at AS last_active_at,
    NULL AS first_missing_at,
    NULL AS confirmed_end_at,
    o.last_sale_price_usd,
    o.last_normal_price_usd,
    o.last_discount_pct,
    0 AS verification_attempt_count,
    NULL AS last_checked_at,
    'ACTIVE' AS lifecycle_status,
    'MAIN_CHART' AS evidence_source,
    FALSE AS needs_verification
FROM object_summary o
WHERE o.last_listed_run_seq = (SELECT run_seq FROM latest_run);
