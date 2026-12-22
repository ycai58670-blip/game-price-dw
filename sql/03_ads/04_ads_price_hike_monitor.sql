-- ============================================================
-- ADS 4: 跨日价格演变与“疑似先涨价再打折”监控 (ads_price_hike_monitor)
-- ============================================================
CREATE OR REPLACE TABLE ads_price_hike_monitor AS
WITH params AS (
    SELECT
        CAST(0.01 AS DECIMAL(10, 2)) AS price_epsilon_usd,  -- 美分容差（美元）
        5.0                          AS min_hike_pct        -- 原价涨幅 >= 5% 才视为显著涨价
),
base AS (
    SELECT
        snapshot_date,
        store_id,
        store_name,
        game_id,
        game_title,
        sale_price_usd,
        normal_price_usd,
        ROUND(CAST(discount_pct AS DOUBLE), 2) AS discount_pct
    FROM dwd_deal_daily_snapshot
    WHERE normal_price_usd > 0
      AND sale_price_usd >= 0
),
hist_window AS (
    SELECT
        *,
        LAG(snapshot_date) OVER (
            PARTITION BY store_id, game_id ORDER BY snapshot_date
        ) AS prev_obs_date,
        LAG(normal_price_usd) OVER (
            PARTITION BY store_id, game_id ORDER BY snapshot_date
        ) AS prev_normal_price_usd,
        LAG(sale_price_usd) OVER (
            PARTITION BY store_id, game_id ORDER BY snapshot_date
        ) AS prev_sale_price_usd,
        COUNT(*) OVER (
            PARTITION BY store_id, game_id
            ORDER BY snapshot_date
            RANGE BETWEEN INTERVAL 30 DAY PRECEDING AND INTERVAL 1 DAY PRECEDING
        ) AS prior_30d_obs_cnt,
        MIN(normal_price_usd) OVER (
            PARTITION BY store_id, game_id
            ORDER BY snapshot_date
            RANGE BETWEEN INTERVAL 30 DAY PRECEDING AND INTERVAL 1 DAY PRECEDING
        ) AS prior_30d_min_normal_usd,
        MIN(sale_price_usd) OVER (
            PARTITION BY store_id, game_id
            ORDER BY snapshot_date
            RANGE BETWEEN INTERVAL 30 DAY PRECEDING AND INTERVAL 1 DAY PRECEDING
        ) AS prior_30d_min_sale_usd
    FROM base
),
metrics AS (
    SELECT
        h.*,
        date_diff('day', h.prev_obs_date, h.snapshot_date) AS days_since_prev_obs,
        CASE
            WHEN h.prior_30d_min_normal_usd IS NOT NULL AND h.prior_30d_min_normal_usd > 0
            THEN ROUND(
                CAST(h.normal_price_usd - h.prior_30d_min_normal_usd AS DOUBLE) * 100.0
                / CAST(h.prior_30d_min_normal_usd AS DOUBLE),
                2
            )
            ELSE NULL
        END AS msrp_hike_pct_vs_30d,
        CASE
            WHEN h.prior_30d_min_normal_usd IS NOT NULL AND h.prior_30d_min_normal_usd > 0
            THEN ROUND(
                CAST(h.prior_30d_min_normal_usd - h.sale_price_usd AS DOUBLE) * 100.0
                / CAST(h.prior_30d_min_normal_usd AS DOUBLE),
                2
            )
            ELSE NULL
        END AS true_discount_vs_hist_msrp_pct
    FROM hist_window h
)
SELECT
    m.snapshot_date,
    m.store_id,
    m.store_name,
    m.game_id,
    m.game_title,
    m.sale_price_usd,
    m.normal_price_usd,
    m.discount_pct AS advertised_discount_pct,
    m.prior_30d_obs_cnt,
    m.days_since_prev_obs,
    m.prior_30d_min_normal_usd,
    m.prior_30d_min_sale_usd,
    m.msrp_hike_pct_vs_30d,
    m.true_discount_vs_hist_msrp_pct,
    CASE
        WHEN m.prior_30d_obs_cnt = 0 THEN 'FIRST_SEEN_30D'
        WHEN m.normal_price_usd > m.prior_30d_min_normal_usd + p.price_epsilon_usd
         AND m.msrp_hike_pct_vs_30d >= p.min_hike_pct
         AND m.discount_pct > 0
         AND m.sale_price_usd >= m.prior_30d_min_sale_usd - p.price_epsilon_usd
        THEN 'SUSPECT_FAKE_DISCOUNT_SEVERE'
        WHEN m.normal_price_usd > m.prior_30d_min_normal_usd + p.price_epsilon_usd
         AND m.msrp_hike_pct_vs_30d >= p.min_hike_pct
         AND m.discount_pct > 0
         AND m.sale_price_usd < m.prior_30d_min_sale_usd - p.price_epsilon_usd
        THEN 'SUSPECT_INFLATED_DISCOUNT'
        WHEN m.normal_price_usd > m.prior_30d_min_normal_usd + p.price_epsilon_usd
         AND m.msrp_hike_pct_vs_30d >= p.min_hike_pct
         AND m.discount_pct = 0
        THEN 'MSRP_HIKE_NO_DISCOUNT'
        WHEN m.normal_price_usd <= m.prior_30d_min_normal_usd + p.price_epsilon_usd
         AND m.sale_price_usd < m.prior_30d_min_sale_usd - p.price_epsilon_usd
        THEN 'NEW_30D_LOW'
        ELSE 'NORMAL'
    END AS price_behavior_tag
FROM metrics m
CROSS JOIN params p;
