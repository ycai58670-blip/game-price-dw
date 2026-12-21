-- 1. 非空检查
SELECT
    'dwd_not_empty' AS check_name,
    'ERROR' AS severity,
    CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END AS failed_rows
FROM dwd_deal_daily_snapshot

UNION ALL

-- 2. 联合主键唯一性检查 (snapshot_date, deal_id)
SELECT
    'dwd_pk_unique' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM (
    SELECT snapshot_date, deal_id
    FROM dwd_deal_daily_snapshot
    GROUP BY snapshot_date, deal_id
    HAVING COUNT(*) > 1
)

UNION ALL

-- 3. 汇率关联完整性检查
SELECT
    'dwd_fx_not_null' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE sale_price_cny IS NULL

UNION ALL

-- 4. 商店维表关联完整性检查
SELECT
    'dwd_store_matched' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE store_name IS NULL

UNION ALL

-- 5. 价格业务合理性检查（折后价不应高于原价或为负）
SELECT
    'dwd_price_logic' AS check_name,
    'WARN' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_deal_daily_snapshot
WHERE sale_price_usd < 0
   OR normal_price_usd < 0
   OR sale_price_usd > normal_price_usd;