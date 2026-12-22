CREATE OR REPLACE TABLE ads_recent_low_tag AS
WITH valid_runs AS (
    SELECT snapshot_date, run_id, started_at_utc,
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
date_span AS (
    SELECT
        MIN(snapshot_date) AS first_snapshot_date,
        MAX(snapshot_date) AS latest_snapshot_date,
        DATE_DIFF('day', MIN(snapshot_date), MAX(snapshot_date)) + 1 AS observed_span_days
    FROM valid_runs
),
window_config AS (
    SELECT
        *,
        CASE WHEN observed_span_days >= 30 THEN 30 END AS window_days,
        CASE WHEN observed_span_days >= 30 THEN 24 END AS minimum_observed_days
    FROM date_span
),
latest_run AS (
    SELECT snapshot_date, run_id
    FROM valid_runs
    ORDER BY run_seq DESC
    LIMIT 1
),
observations AS (
    SELECT
        d.snapshot_date,
        d.run_id,
        d.store_id,
        d.game_id,
        MIN(d.sale_price_usd) AS observed_price_usd
    FROM dwd_deal_daily_snapshot d
    JOIN valid_runs r USING (snapshot_date, run_id)
    WHERE d.sale_price_usd IS NOT NULL
      AND d.sale_price_usd > 0
    GROUP BY d.snapshot_date, d.run_id, d.store_id, d.game_id
),
current_objects AS (
    SELECT
        snapshot_date,
        run_id,
        store_id,
        game_id,
        MIN(sale_price_usd) AS current_price_usd
    FROM dwd_deal_daily_snapshot
    WHERE snapshot_date = (SELECT snapshot_date FROM latest_run)
      AND run_id = (SELECT run_id FROM latest_run)
      AND sale_price_usd > 0
    GROUP BY snapshot_date, run_id, store_id, game_id
),
window_stats AS (
    SELECT
        c.snapshot_date,
        c.run_id,
        c.store_id,
        c.game_id,
        c.current_price_usd,
        wc.window_days,
        wc.minimum_observed_days,
        COUNT(DISTINCT o.snapshot_date) AS observed_days,
        MIN(o.observed_price_usd) AS window_low_usd,
        MAX(o.observed_price_usd) AS window_high_usd
    FROM current_objects c
    CROSS JOIN window_config wc
    LEFT JOIN observations o
      ON o.store_id = c.store_id
     AND o.game_id = c.game_id
     AND o.snapshot_date BETWEEN wc.latest_snapshot_date - (wc.window_days - 1) * INTERVAL 1 DAY
                             AND wc.latest_snapshot_date
    GROUP BY c.snapshot_date, c.run_id, c.store_id, c.game_id, c.current_price_usd,
             wc.window_days, wc.minimum_observed_days
)
SELECT
    snapshot_date,
    run_id,
    store_id,
    game_id,
    current_price_usd,
    window_days,
    minimum_observed_days,
    observed_days,
    window_low_usd,
    CASE
        WHEN window_days IS NOT NULL
         AND observed_days >= minimum_observed_days
         AND current_price_usd = window_low_usd
         AND window_high_usd > current_price_usd
        THEN TRUE
        ELSE FALSE
    END AS is_recent_low
FROM window_stats;
