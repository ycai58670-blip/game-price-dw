-- 3. 汇率关联完整性检查
SELECT
    'dwd_fx_not_null' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE sale_price_cny IS NULL;
