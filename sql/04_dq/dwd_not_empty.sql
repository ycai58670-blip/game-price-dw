-- 1. 非空检查
SELECT
    'dwd_not_empty' AS check_name,
    'ERROR' AS severity,
    CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END AS failed_rows
FROM dwd_deal_daily_snapshot;
