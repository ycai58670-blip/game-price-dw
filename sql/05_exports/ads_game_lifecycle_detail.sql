SELECT *
FROM ads_game_lifecycle_detail
ORDER BY
    snapshot_date DESC,
    lifecycle_bucket,
    original_price_tier,
    median_discount_pct ASC,
    median_sale_price_usd DESC,
    game_title,
    game_id;
