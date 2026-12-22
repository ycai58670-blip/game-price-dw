SELECT * FROM ads_price_hike_monitor
WHERE price_behavior_tag IN (
    'SUSPECT_FAKE_DISCOUNT_SEVERE',
    'SUSPECT_INFLATED_DISCOUNT',
    'NEW_30D_LOW'
)
ORDER BY snapshot_date DESC, msrp_hike_pct_vs_30d DESC NULLS LAST, store_id, game_id;
