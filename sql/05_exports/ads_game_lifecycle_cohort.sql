SELECT *
FROM ads_game_lifecycle_cohort
ORDER BY
    snapshot_date DESC,
    CASE lifecycle_bucket
        WHEN 'UNDER_6_MONTHS' THEN 1
        WHEN '6_TO_12_MONTHS' THEN 2
        WHEN '1_TO_2_YEARS' THEN 3
        WHEN '2_TO_5_YEARS' THEN 4
        ELSE 5
    END,
    original_price_tier;
