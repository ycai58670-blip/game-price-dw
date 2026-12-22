SELECT
    'ads_top_value_deals_score_formula' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM ads_top_value_deals
WHERE ABS(
    deal_value_index
    - ROUND(
        0.60 * bayesian_rating
        + 0.40 * LEAST(100.0, GREATEST(0.0, discount_pct)),
        2
    )
) > 0.01;
