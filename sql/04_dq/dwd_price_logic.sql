-- 5. 价格业务合理性检查（折后价不应高于原价或为负）
SELECT
    'dwd_price_logic' AS check_name,
    'WARN' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE sale_price_usd < 0
   OR normal_price_usd < 0
   OR sale_price_usd > normal_price_usd;
