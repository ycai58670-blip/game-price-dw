-- 6. 贝叶斯平滑评分与捡漏指数范围检查 [0, 100]
SELECT
    'ads_top_value_deals_score_range' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM ads_top_value_deals
WHERE bayesian_rating IS NULL OR bayesian_rating < 0 OR bayesian_rating > 100
   OR deal_value_index IS NULL OR deal_value_index < 0 OR deal_value_index > 100;
