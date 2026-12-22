SELECT
    'dwd_release_date_after_snapshot' AS check_name,
    'WARN' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE release_date > snapshot_date;
