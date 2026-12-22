SELECT
    'dwd_release_date_valid' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE release_date = DATE '1970-01-01';
