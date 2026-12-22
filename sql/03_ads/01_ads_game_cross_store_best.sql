-- 1. 跨店同款比价表（定位每款游戏当日最低价门店及跨店价差）
CREATE OR REPLACE TABLE ads_game_cross_store_best AS
WITH ranked AS (
    SELECT
        snapshot_date,
        game_id,
        game_title,
        store_name AS best_store_name,
        sale_price_usd AS best_price_usd,
        sale_price_cny AS best_price_cny,
        normal_price_usd,
        discount_pct AS best_discount_pct,
        steam_rating_pct,
        steam_rating_count,
        deal_rating,
        COUNT(DISTINCT store_id) OVER (PARTITION BY snapshot_date, game_id) AS listed_store_cnt,
        MAX(sale_price_usd) OVER (PARTITION BY snapshot_date, game_id) AS max_price_usd,
        ROW_NUMBER() OVER (
            PARTITION BY snapshot_date, game_id
            ORDER BY sale_price_usd ASC, discount_pct DESC, deal_id ASC
        ) AS rn
    FROM dwd_deal_daily_snapshot
    WHERE sale_price_usd IS NOT NULL
)
SELECT
    snapshot_date,
    game_id,
    game_title,
    best_store_name,
    best_price_usd,
    best_price_cny,
    normal_price_usd,
    best_discount_pct,
    listed_store_cnt,
    ROUND(max_price_usd - best_price_usd, 2) AS cross_store_spread_usd,
    steam_rating_pct,
    steam_rating_count,
    deal_rating
FROM ranked
WHERE rn = 1;
