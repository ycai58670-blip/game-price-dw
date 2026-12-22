CREATE OR REPLACE TABLE ads_critic_player_gap AS
WITH params AS (
    SELECT
        20.0 AS indie_price_ceiling_usd,
        40.0 AS aaa_price_floor_usd
),
game_daily AS (
    SELECT
        snapshot_date,
        game_id,
        game_title,
        AVG(CAST(metacritic_score AS DOUBLE)) AS metacritic_score,
        AVG(CAST(steam_rating_pct AS DOUBLE)) AS steam_rating_pct,
        MAX(normal_price_usd) AS normal_price_usd,
        MAX(sale_price_usd) AS sale_price_usd,
        SUM(COALESCE(steam_rating_count, 0)) AS steam_rating_count
    FROM dwd_deal_daily_snapshot
    GROUP BY snapshot_date, game_id, game_title
),
standardized AS (
    SELECT
        *,
        AVG(metacritic_score) FILTER (WHERE metacritic_score IS NOT NULL)
            OVER (PARTITION BY snapshot_date) AS critic_mean,
        STDDEV_POP(metacritic_score) FILTER (WHERE metacritic_score IS NOT NULL)
            OVER (PARTITION BY snapshot_date) AS critic_stddev,
        AVG(steam_rating_pct) FILTER (WHERE steam_rating_pct IS NOT NULL)
            OVER (PARTITION BY snapshot_date) AS player_mean,
        STDDEV_POP(steam_rating_pct) FILTER (WHERE steam_rating_pct IS NOT NULL)
            OVER (PARTITION BY snapshot_date) AS player_stddev
    FROM game_daily
),
classified AS (
    SELECT
        s.*,
        CASE
            WHEN normal_price_usd < p.indie_price_ceiling_usd THEN 'INDIE_UNDER_20_USD'
            WHEN normal_price_usd < p.aaa_price_floor_usd THEN 'MID_20_TO_40_USD'
            WHEN normal_price_usd >= p.aaa_price_floor_usd THEN 'AAA_40_USD_AND_UP'
            ELSE 'UNKNOWN_PRICE'
        END AS original_price_tier,
        CASE
            WHEN metacritic_score IS NULL OR steam_rating_pct IS NULL THEN NULL
            WHEN critic_stddev = 0 OR player_stddev = 0 THEN NULL
            WHEN (metacritic_score - critic_mean) / critic_stddev >= 0
             AND (steam_rating_pct - player_mean) / player_stddev >= 0 THEN 'BOTH_HIGH'
            WHEN (metacritic_score - critic_mean) / critic_stddev < 0
             AND (steam_rating_pct - player_mean) / player_stddev >= 0 THEN 'PLAYER_FAVORITE_CRITIC_UNDERRATED'
            WHEN (metacritic_score - critic_mean) / critic_stddev >= 0
             AND (steam_rating_pct - player_mean) / player_stddev < 0 THEN 'CRITIC_PRAISED_PLAYER_DISAPPOINTED'
            ELSE 'BOTH_LOW'
        END AS reception_quadrant,
        CASE
            WHEN metacritic_score IS NOT NULL AND critic_stddev > 0
            THEN ROUND((metacritic_score - critic_mean) / critic_stddev, 8)
            ELSE NULL
        END AS critic_z_score,
        CASE
            WHEN steam_rating_pct IS NOT NULL AND player_stddev > 0
            THEN ROUND((steam_rating_pct - player_mean) / player_stddev, 8)
            ELSE NULL
        END AS player_z_score
    FROM standardized s
    CROSS JOIN params p
),
tier_stats AS (
    SELECT
        snapshot_date,
        original_price_tier,
        COUNT(*) AS game_count,
        COUNT(*) FILTER (WHERE metacritic_score IS NULL) AS missing_metacritic_count,
        CAST(COUNT(*) FILTER (WHERE metacritic_score IS NULL) AS DOUBLE) / NULLIF(COUNT(*), 0)
            AS metacritic_missing_rate
    FROM classified
    GROUP BY snapshot_date, original_price_tier
)
SELECT
    c.snapshot_date,
    c.game_id,
    c.game_title,
    c.normal_price_usd,
    c.sale_price_usd,
    c.original_price_tier,
    c.metacritic_score,
    c.steam_rating_pct,
    c.critic_z_score,
    c.player_z_score,
    c.critic_z_score - c.player_z_score AS critic_player_gap,
    c.reception_quadrant,
    c.steam_rating_count,
    t.game_count AS tier_game_count,
    t.missing_metacritic_count AS tier_missing_metacritic_count,
    t.metacritic_missing_rate AS tier_metacritic_missing_rate
FROM classified c
JOIN tier_stats t USING (snapshot_date, original_price_tier);
