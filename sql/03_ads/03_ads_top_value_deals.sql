-- ============================================================
-- ADS 3: 贝叶斯修正口碑与折扣综合推荐榜 (ads_top_value_deals)
-- ============================================================
CREATE OR REPLACE TABLE ads_top_value_deals AS
WITH params AS (
    SELECT
        100.0 AS min_prior_m,       -- 贝叶斯先验置信下限
        0.60  AS weight_rating,     -- 贝叶斯修正口碑权重
        0.40  AS weight_discount   -- 折扣深度权重
),
valid_rated_deals AS (
    SELECT
        snapshot_date,
        deal_id,
        store_id,
        store_name,
        game_id,
        game_title,
        sale_price_usd,
        normal_price_usd,
        CAST(discount_pct AS DOUBLE) AS discount_pct,
        metacritic_score,
        CAST(steam_rating_pct AS DOUBLE) AS steam_rating_pct,
        CAST(steam_rating_count AS BIGINT) AS steam_rating_count,
        deal_rating
    FROM dwd_deal_daily_snapshot
    WHERE steam_rating_count > 0
      AND steam_rating_pct IS NOT NULL
      AND sale_price_usd > 0
),
game_rating_prior AS (
    SELECT
        snapshot_date,
        game_id,
        arg_max(steam_rating_pct, steam_rating_count) AS game_rating_pct
    FROM valid_rated_deals
    GROUP BY snapshot_date, game_id
),
daily_prior AS (
    SELECT
        g.snapshot_date,
        AVG(g.game_rating_pct) AS prior_mean_c,
        MAX(p.min_prior_m) AS prior_threshold_m
    FROM game_rating_prior g
    CROSS JOIN params p
    GROUP BY g.snapshot_date
),
cross_store_stats AS (
    SELECT
        d.*,
        pr.prior_mean_c,
        pr.prior_threshold_m,
        COUNT(*) OVER (PARTITION BY d.snapshot_date, d.game_id) AS listed_store_cnt,
        MIN(d.sale_price_usd) OVER (PARTITION BY d.snapshot_date, d.game_id) AS min_store_price_usd,
        MAX(d.sale_price_usd) OVER (PARTITION BY d.snapshot_date, d.game_id) AS max_store_price_usd
    FROM valid_rated_deals d
    JOIN daily_prior pr
      ON d.snapshot_date = pr.snapshot_date
),
scored_deals AS (
    SELECT
        snapshot_date,
        deal_id,
        store_id,
        store_name,
        game_id,
        game_title,
        sale_price_usd,
        normal_price_usd,
        ROUND(discount_pct, 2) AS discount_pct,
        metacritic_score,
        ROUND(steam_rating_pct, 2) AS raw_steam_rating_pct,
        steam_rating_count,
        deal_rating,
        ROUND(prior_mean_c, 2) AS prior_mean_c,
        ROUND(prior_threshold_m, 0) AS prior_threshold_m,
        ROUND(
            (CAST(steam_rating_count AS DOUBLE) / (steam_rating_count + prior_threshold_m)) * steam_rating_pct
            + (prior_threshold_m / (steam_rating_count + prior_threshold_m)) * prior_mean_c,
            2
        ) AS bayesian_rating,
        listed_store_cnt,
        (sale_price_usd = min_store_price_usd) AS is_lowest_store_today,
        ROUND(
            CASE
                WHEN listed_store_cnt > 1 AND max_store_price_usd > 0
                THEN LEAST(
                    100.0,
                    GREATEST(
                        0.0,
                        CAST(max_store_price_usd - sale_price_usd AS DOUBLE) * 100.0 / CAST(max_store_price_usd AS DOUBLE)
                    )
                )
                ELSE 0.0
            END,
            2
        ) AS price_advantage_pct
    FROM cross_store_stats
),
final_scored AS (
    SELECT
        s.*,
        ROUND(s.bayesian_rating - s.raw_steam_rating_pct, 2) AS rating_shrinkage_delta,
        ROUND(
            p.weight_rating * s.bayesian_rating
            + p.weight_discount * LEAST(100.0, GREATEST(0.0, s.discount_pct)),
            2
        ) AS deal_value_index
    FROM scored_deals s
    CROSS JOIN params p
)
SELECT
    snapshot_date,
    deal_id,
    store_id,
    store_name,
    game_id,
    game_title,
    sale_price_usd,
    normal_price_usd,
    discount_pct,
    metacritic_score,
    raw_steam_rating_pct,
    steam_rating_count,
    deal_rating,
    prior_mean_c,
    prior_threshold_m,
    bayesian_rating,
    rating_shrinkage_delta,
    listed_store_cnt,
    is_lowest_store_today,
    price_advantage_pct,
    deal_value_index,
    ROW_NUMBER() OVER (
        PARTITION BY snapshot_date
        ORDER BY raw_steam_rating_pct DESC, steam_rating_count DESC, game_id, store_id, deal_id
    ) AS raw_rating_rank,
    ROW_NUMBER() OVER (
        PARTITION BY snapshot_date
        ORDER BY bayesian_rating DESC, steam_rating_count DESC, game_id, store_id, deal_id
    ) AS bayesian_rating_rank,
    ROW_NUMBER() OVER (
        PARTITION BY snapshot_date
        ORDER BY deal_value_index DESC, steam_rating_count DESC, game_id, store_id, deal_id
    ) AS deal_value_rank
FROM final_scored;
