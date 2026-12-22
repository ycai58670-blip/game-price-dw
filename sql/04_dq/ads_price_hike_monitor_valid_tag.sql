-- 7. 价格异动监控标签枚举合法性检查
SELECT
    'ads_price_hike_monitor_valid_tag' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM ads_price_hike_monitor
WHERE price_behavior_tag IS NULL
   OR price_behavior_tag NOT IN (
       'FIRST_SEEN_30D',
       'SUSPECT_FAKE_DISCOUNT_SEVERE',
       'SUSPECT_INFLATED_DISCOUNT',
       'MSRP_HIKE_NO_DISCOUNT',
       'NEW_30D_LOW',
       'NORMAL'
   );
