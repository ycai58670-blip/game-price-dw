CREATE OR REPLACE TABLE ads_index_benchmark AS
WITH params AS (
    SELECT
        0.60 AS base_rating_weight,
        0.40 AS base_discount_weight,
        0.50 AS balanced_rating_weight,
        0.35 AS balanced_discount_weight,
        0.15 AS balanced_price_advantage_weight,
        0.70 AS rating_heavy_rating_weight,
        0.30 AS rating_heavy_discount_weight,
        20 AS top_n
),
official_scores AS (
    SELECT
        snapshot_date,
        game_id,
        game_title,
        AVG(deal_rating) AS official_deal_rating
    FROM dwd_deal_daily_snapshot
    WHERE deal_rating IS NOT NULL
    GROUP BY snapshot_date, game_id, game_title
),
features AS (
    SELECT
        snapshot_date,
        game_id,
        game_title,
        AVG(bayesian_rating) AS bayesian_rating,
        AVG(LEAST(100.0, GREATEST(0.0, discount_pct))) AS discount_component,
        AVG(price_advantage_pct) AS price_advantage_component,
        MIN(deal_value_rank) AS existing_deal_value_rank
    FROM ads_top_value_deals
    GROUP BY snapshot_date, game_id, game_title
),
scored AS (
    SELECT
        f.*,
        o.official_deal_rating,
        ROUND(
            p.base_rating_weight * f.bayesian_rating
            + p.base_discount_weight * f.discount_component,
            2
        ) AS base_index_score,
        ROUND(
            p.balanced_rating_weight * f.bayesian_rating
            + p.balanced_discount_weight * f.discount_component
            + p.balanced_price_advantage_weight * f.price_advantage_component,
            2
        ) AS balanced_index_score,
        ROUND(
            p.rating_heavy_rating_weight * f.bayesian_rating
            + p.rating_heavy_discount_weight * f.discount_component,
            2
        ) AS rating_heavy_index_score,
        p.top_n
    FROM features f
    JOIN official_scores o USING (snapshot_date, game_id, game_title)
    CROSS JOIN params p
),
ranked AS (
    SELECT
        *,
        RANK() OVER (PARTITION BY snapshot_date ORDER BY official_deal_rating DESC) AS official_rank,
        RANK() OVER (PARTITION BY snapshot_date ORDER BY base_index_score DESC) AS base_index_rank,
        RANK() OVER (PARTITION BY snapshot_date ORDER BY balanced_index_score DESC) AS balanced_index_rank,
        RANK() OVER (PARTITION BY snapshot_date ORDER BY rating_heavy_index_score DESC) AS rating_heavy_index_rank
    FROM scored
),
metrics AS (
    SELECT
        snapshot_date,
        ROUND(CORR(official_rank, base_index_rank), 8) AS spearman_rank_correlation,
        COUNT(*) FILTER (WHERE official_rank <= top_n AND base_index_rank <= top_n) AS base_top20_overlap,
        COUNT(*) FILTER (WHERE official_rank <= top_n OR base_index_rank <= top_n) AS base_top20_union,
        COUNT(*) FILTER (WHERE base_index_rank <= top_n AND balanced_index_rank <= top_n) AS balanced_top20_overlap,
        COUNT(*) FILTER (WHERE base_index_rank <= top_n OR balanced_index_rank <= top_n) AS balanced_top20_union,
        COUNT(*) FILTER (WHERE base_index_rank <= top_n AND rating_heavy_index_rank <= top_n) AS rating_heavy_top20_overlap,
        COUNT(*) FILTER (WHERE base_index_rank <= top_n OR rating_heavy_index_rank <= top_n) AS rating_heavy_top20_union
    FROM ranked
    GROUP BY snapshot_date
),
disagreements AS (
    SELECT
        *,
        CASE
            WHEN official_rank <= top_n AND base_index_rank > top_n THEN 'OFFICIAL_HIGH_MODEL_LOWER'
            WHEN base_index_rank <= top_n AND official_rank > top_n THEN 'MODEL_SURFACED_OFFICIAL_LOWER'
            ELSE 'RANKS_WITHIN_TOP20_OR_OUTSIDE'
        END AS disagreement_type,
        ROW_NUMBER() OVER (
            PARTITION BY snapshot_date,
                CASE
                    WHEN official_rank <= top_n AND base_index_rank > top_n THEN 'OFFICIAL_HIGH_MODEL_LOWER'
                    WHEN base_index_rank <= top_n AND official_rank > top_n THEN 'MODEL_SURFACED_OFFICIAL_LOWER'
                    ELSE 'RANKS_WITHIN_TOP20_OR_OUTSIDE'
                END
            ORDER BY ABS(base_index_rank - official_rank) DESC, game_id
        ) AS disagreement_rank
    FROM ranked
)
SELECT
    r.snapshot_date,
    r.game_id,
    r.game_title,
    r.official_deal_rating,
    r.official_rank,
    r.base_index_score,
    r.base_index_rank,
    r.balanced_index_score,
    r.balanced_index_rank,
    r.rating_heavy_index_score,
    r.rating_heavy_index_rank,
    r.base_index_rank - r.official_rank AS rank_delta,
    r.disagreement_type,
    r.disagreement_rank,
    m.spearman_rank_correlation,
    m.base_top20_overlap,
    m.base_top20_union,
    CAST(m.base_top20_overlap AS DOUBLE) / NULLIF(m.base_top20_union, 0) AS base_top20_jaccard,
    CAST(m.balanced_top20_overlap AS DOUBLE) / NULLIF(m.balanced_top20_union, 0) AS balanced_weight_top20_jaccard,
    CAST(m.rating_heavy_top20_overlap AS DOUBLE) / NULLIF(m.rating_heavy_top20_union, 0) AS rating_heavy_top20_jaccard
FROM disagreements r
JOIN metrics m USING (snapshot_date);
