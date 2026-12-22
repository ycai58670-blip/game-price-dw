CREATE OR REPLACE TABLE ads_game_lifecycle_cohort AS
SELECT
    snapshot_date,
    lifecycle_bucket,
    original_price_tier,
    COUNT(*) AS game_count,
    MEDIAN(median_discount_pct) AS cohort_median_discount_pct,
    MEDIAN(median_sale_price_usd) AS cohort_median_sale_price_usd,
    MEDIAN(median_normal_price_usd) AS cohort_median_normal_price_usd,
    COUNT(*) FILTER (WHERE is_deep_discount) AS deep_discount_game_count,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE is_deep_discount) / NULLIF(COUNT(*), 0),
        2
    ) AS deep_discount_game_share_pct,
    ROUND(AVG(listed_store_count), 2) AS avg_listed_store_count
FROM ads_game_lifecycle_detail
GROUP BY snapshot_date, lifecycle_bucket, original_price_tier;
