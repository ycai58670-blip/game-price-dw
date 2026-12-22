CREATE OR REPLACE TABLE dwd_deal_daily_snapshot AS
WITH raw_deals AS (
    SELECT
        CAST(snapshot_date AS DATE) AS snapshot_date,
        CAST(run_id AS VARCHAR) AS run_id,
        CAST(dealID AS VARCHAR) AS deal_id,
        CAST(gameID AS VARCHAR) AS game_id,
        CAST(storeID AS VARCHAR) AS store_id,
        NULLIF(TRIM(CAST(steamAppID AS VARCHAR)), '') AS steam_app_id,
        TRIM(CAST(title AS VARCHAR)) AS game_title,
        TRIM(CAST(internalName AS VARCHAR)) AS internal_name,
        TRY_CAST(salePrice AS DECIMAL(10, 2)) AS sale_price_usd,
        TRY_CAST(normalPrice AS DECIMAL(10, 2)) AS normal_price_usd,
        COALESCE(TRY_CAST(isOnSale AS INTEGER), 0) = 1 AS is_on_sale,
        ROUND(TRY_CAST(savings AS DECIMAL(10, 4)), 2) AS discount_pct,
        NULLIF(TRY_CAST(metacriticScore AS INTEGER), 0) AS metacritic_score,
        NULLIF(TRIM(CAST(steamRatingText AS VARCHAR)), '') AS steam_rating_text,
        CASE WHEN COALESCE(TRY_CAST(steamRatingCount AS INTEGER), 0) > 0
             THEN TRY_CAST(steamRatingPercent AS INTEGER) END AS steam_rating_pct,
        NULLIF(TRY_CAST(steamRatingCount AS INTEGER), 0) AS steam_rating_count,
        TRY_CAST(dealRating AS DECIMAL(4, 1)) AS deal_rating,
        CASE WHEN TRY_CAST(releaseDate AS BIGINT) > 0
             THEN CAST(to_timestamp(TRY_CAST(releaseDate AS BIGINT)) AS DATE) END AS release_date,
        CASE WHEN TRY_CAST(lastChange AS BIGINT) > 0
             THEN to_timestamp(TRY_CAST(lastChange AS BIGINT)) END AS last_change_at_utc,
        CAST(ingested_at_utc AS TIMESTAMPTZ) AS ingested_at_utc,
        ROW_NUMBER() OVER (
            PARTITION BY CAST(snapshot_date AS DATE), CAST(run_id AS VARCHAR), CAST(dealID AS VARCHAR)
            ORDER BY CAST(ingested_at_utc AS TIMESTAMPTZ) DESC
        ) AS rn
    FROM read_parquet('data/ods/deals/**/*.parquet', union_by_name = true)
),
deals_dedup AS (
    SELECT * EXCLUDE (rn) FROM raw_deals WHERE rn = 1
),
game_steam_rating AS (
    SELECT
        snapshot_date,
        run_id,
        game_id,
        arg_max(steam_rating_pct, steam_rating_count) AS game_steam_rating_pct,
        MAX(steam_rating_count) AS game_steam_rating_count
    FROM deals_dedup
    WHERE steam_rating_pct IS NOT NULL
      AND steam_rating_count > 0
    GROUP BY snapshot_date, run_id, game_id
),
fx_matched AS (
    SELECT
        d.snapshot_date,
        f.rate_date AS fx_rate_date,
        f.usd_to_cny,
        f.usd_to_eur,
        ROW_NUMBER() OVER (PARTITION BY d.snapshot_date ORDER BY f.rate_date DESC) AS rn
    FROM (SELECT DISTINCT snapshot_date FROM deals_dedup) d
    LEFT JOIN dim_fx_daily f ON f.rate_date <= d.snapshot_date
)
SELECT
    d.snapshot_date,
    d.run_id,
    d.deal_id,
    d.game_id,
    d.store_id,
    s.store_name,
    d.steam_app_id,
    d.game_title,
    d.internal_name,
    d.sale_price_usd,
    d.normal_price_usd,
    ROUND(d.sale_price_usd * fx.usd_to_cny, 2) AS sale_price_cny,
    ROUND(d.normal_price_usd * fx.usd_to_cny, 2) AS normal_price_cny,
    ROUND(d.sale_price_usd * fx.usd_to_eur, 2) AS sale_price_eur,
    d.is_on_sale,
    d.discount_pct,
    d.metacritic_score,
    d.steam_rating_text,
    COALESCE(d.steam_rating_pct, gr.game_steam_rating_pct) AS steam_rating_pct,
    COALESCE(d.steam_rating_count, gr.game_steam_rating_count) AS steam_rating_count,
    d.deal_rating,
    d.release_date,
    d.last_change_at_utc,
    fx.fx_rate_date,
    d.ingested_at_utc
FROM deals_dedup d
LEFT JOIN dim_store s ON d.store_id = s.store_id
LEFT JOIN game_steam_rating gr
  ON d.snapshot_date = gr.snapshot_date
 AND d.run_id = gr.run_id
 AND d.game_id = gr.game_id
LEFT JOIN fx_matched fx ON d.snapshot_date = fx.snapshot_date AND fx.rn = 1;
