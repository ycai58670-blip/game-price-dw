-- 4. 商店维表关联完整性检查
SELECT
    'dwd_store_matched' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE store_name IS NULL;
