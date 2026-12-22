-- 2. 数字商店日度促销 KPI 监控表
CREATE OR REPLACE TABLE ads_store_discount_kpi AS
SELECT
    snapshot_date,
    store_id,
    store_name,
    COUNT(*) AS active_deal_cnt,
    ROUND(AVG(discount_pct), 2) AS avg_discount_pct,
    ROUND(AVG(sale_price_usd), 2) AS avg_sale_price_usd,
    ROUND(AVG(sale_price_cny), 2) AS avg_sale_price_cny,
    COUNT(*) FILTER (WHERE discount_pct >= 50) AS deep_discount_cnt,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE steam_rating_pct >= 80 AND steam_rating_count >= 100) / COUNT(*),
        2
    ) AS high_reputation_share_pct,
    ROUND(AVG(metacritic_score), 1) AS avg_metacritic_score
FROM dwd_deal_daily_snapshot
GROUP BY snapshot_date, store_id, store_name;
