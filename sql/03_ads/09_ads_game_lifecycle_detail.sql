CREATE OR REPLACE TABLE ads_game_lifecycle_detail AS
WITH params AS (
    SELECT
        6 AS six_months,
        12 AS twelve_months,
        24 AS two_years,
        60 AS five_years,
        15.0 AS indie_price_ceiling_usd,
        40.0 AS large_game_price_floor_usd,
        50.0 AS deep_discount_threshold_pct
),
game_daily AS (
    SELECT
        snapshot_date,
        game_id,
        game_title,
        release_date,
        MEDIAN(normal_price_usd) AS normal_price_usd,
        MEDIAN(sale_price_usd) AS median_sale_price_usd,
        MEDIAN(discount_pct) AS median_discount_pct,
        COUNT(DISTINCT store_id) AS listed_store_count
    FROM dwd_deal_daily_snapshot
    WHERE release_date IS NOT NULL
      AND release_date <> DATE '1970-01-01'
      AND release_date <= snapshot_date
      AND normal_price_usd > 0
      AND sale_price_usd >= 0
    GROUP BY snapshot_date, game_id, game_title, release_date
),
aged AS (
    SELECT
        *,
        DATE_DIFF('month', release_date, snapshot_date) AS release_age_months
    FROM game_daily
)
SELECT
    a.snapshot_date,
    a.game_id,
    a.game_title,
    a.release_date,
    a.release_age_months,
    CASE
        WHEN a.release_age_months < p.six_months THEN 'UNDER_6_MONTHS'
        WHEN a.release_age_months < p.twelve_months THEN '6_TO_12_MONTHS'
        WHEN a.release_age_months < p.two_years THEN '1_TO_2_YEARS'
        WHEN a.release_age_months < p.five_years THEN '2_TO_5_YEARS'
        ELSE '5_YEARS_PLUS'
    END AS lifecycle_bucket,
    CASE
        WHEN a.normal_price_usd < p.indie_price_ceiling_usd THEN 'INDIE_UNDER_15_USD'
        WHEN a.normal_price_usd < p.large_game_price_floor_usd THEN 'MID_15_TO_40_USD'
        ELSE 'LARGE_40_USD_AND_UP'
    END AS original_price_tier,
    ROUND(a.normal_price_usd, 2) AS median_normal_price_usd,
    ROUND(a.median_sale_price_usd, 2) AS median_sale_price_usd,
    ROUND(a.median_discount_pct, 2) AS median_discount_pct,
    a.listed_store_count,
    a.median_discount_pct >= p.deep_discount_threshold_pct AS is_deep_discount
FROM aged a
CROSS JOIN params p;
